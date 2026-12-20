"""SbaCompute: Lambdas, the pipeline state machine written by hand, the HTTP API (AWS-MIGRATION §3, §3.1, §4).

The chain below must equal `sba.pipeline.definition.STEPS`; tests/contract/test_cdk_chain.py checks it on the
synthesised template, so a step added locally and forgotten here fails a test (STACK-LOCAL §0 rule 2).
"""
from pathlib import Path

from aws_cdk import ArnFormat, CfnOutput, Duration, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_integrations as integ
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

BUNDLE = Path(__file__).resolve().parents[2] / "build" / "lambda"
PASSCODE_PARAM = "/sba/write-passcode"
LOGIN_PARAM = "/sba/login"  # SecureString JSON {"users":[{"username","password","role"}]} or the old {"username","password"} (CONTRACTS §14)
AUTH_SECRET_PARAM = "/sba/auth-secret"  # SecureString token-signing secret, created by the deploy step
# Task name -> (handler, memory MB). Order is the pipeline order (Tier 1: Detect → Merge → Publish → Finish).
CHAIN = [("Detect", "sba.lambdas.detect", 1024), ("Merge", "sba.lambdas.merge", 512),
         ("Publish", "sba.lambdas.publish", 512), ("Finish", "sba.lambdas.finish", 256)]


class ComputeStack(Stack):
    def __init__(self, scope: Construct, cid: str, *, stateful, **kw) -> None:
        super().__init__(scope, cid, **kw)
        if not (BUNDLE / "sba").is_dir():
            raise SystemExit(f"Lambda bundle missing at {BUNDLE}: run `make bundle` first (make synth-cdk does).")
        code = lambda_.Code.from_asset(str(BUNDLE))
        base_env = {
            "SBA_STORAGE": "s3", "SBA_STORE": "dynamodb", "SBA_WORKFLOW": "stepfunctions",
            "SBA_BUCKET_RAW": stateful.raw_bucket.bucket_name,
            "SBA_BUCKET_PUBLIC": stateful.public_bucket.bucket_name,
            "SBA_TABLE": stateful.table.table_name,
            "SBA_PARAMS": "sba/params/frozen.json",  # falls back to default.json until the freeze (sba/config.py)
        }

        # One shared pipeline role (AWS-MIGRATION §4: kept simple on purpose).
        pipeline_role = iam.Role(self, "PipelineRole", assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
                                 managed_policies=[iam.ManagedPolicy.from_aws_managed_policy_name(
                                     "service-role/AWSLambdaBasicExecutionRole")])
        stateful.table.grant_read_write_data(pipeline_role)
        stateful.raw_bucket.grant_read_write(pipeline_role)
        stateful.public_bucket.grant_read_write(pipeline_role)

        def fn(name: str, handler: str, memory: int, role, env: dict, timeout_s: int = 300):
            lg = logs.LogGroup(self, f"{name}Logs", retention=logs.RetentionDays.ONE_WEEK)
            return lambda_.Function(
                self, name, runtime=lambda_.Runtime.PYTHON_3_12, architecture=lambda_.Architecture.ARM_64,
                code=code, handler=handler, memory_size=memory, timeout=Duration.seconds(timeout_s),
                role=role, environment=env, log_group=lg)

        steps = {name: fn(name, h, mem, pipeline_role, base_env) for name, h, mem in CHAIN}
        mark_failed = fn("MarkFailed", "sba.lambdas.mark_failed", 256, pipeline_role, base_env, 60)
        # First-deploy check (AWS-MIGRATION §7): `make smoke-aws FN=<this name>` imports scipy.signal on the runtime.
        self.scipy_smoke = fn("ScipySmoke", "sba.lambdas.scipy_smoke", 256, pipeline_role, base_env, 60)

        # The state machine, by hand: Detect → Merge → Publish → Finish; Catch(States.ALL) → MarkFailed → Fail.
        fail = sfn.Fail(self, "Failed", cause="pipeline step failed (see MarkFailed output)")
        mark = tasks.LambdaInvoke(self, "MarkFailedTask", lambda_function=mark_failed, payload_response_only=True,
                                  state_name="MarkFailed").next(fail)
        chain = None
        for name, _, _ in CHAIN:
            t = tasks.LambdaInvoke(self, f"{name}Task", lambda_function=steps[name], payload_response_only=True,
                                   state_name=name)
            t.add_retry(errors=["Lambda.TooManyRequestsException", "Lambda.ServiceException"],
                        max_attempts=3, backoff_rate=2, interval=Duration.seconds(2))
            t.add_catch(mark, errors=["States.ALL"], result_path="$.error")
            chain = t if chain is None else chain.next(t)
        sm_logs = logs.LogGroup(self, "PipelineLogs", retention=logs.RetentionDays.ONE_WEEK)
        self.state_machine = sfn.StateMachine(
            self, "Pipeline", state_machine_name="sba-pipeline", state_machine_type=sfn.StateMachineType.STANDARD,
            definition_body=sfn.DefinitionBody.from_chainable(chain), timeout=Duration.minutes(15),
            logs=sfn.LogOptions(destination=sm_logs, level=sfn.LogLevel.ERROR))

        # The api function: its own narrow role (AWS-MIGRATION §4).
        api_role = iam.Role(self, "ApiRole", assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
                            managed_policies=[iam.ManagedPolicy.from_aws_managed_policy_name(
                                "service-role/AWSLambdaBasicExecutionRole")])
        stateful.raw_bucket.grant_put(api_role, "raw/*")
        stateful.raw_bucket.grant_put(api_role, "derived/alerts/*")  # POST /v1/alerts (CONTRACTS §17)
        # ListBucket on derived/* too: without it S3 answers 403 (not 404) for a missing derived file, and the drive
        # detail of an unprocessed drive would fail instead of falling back to the raw chunks.
        api_role.add_to_policy(iam.PolicyStatement(
            actions=["s3:ListBucket"], resources=[stateful.raw_bucket.bucket_arn],
            conditions={"StringLike": {"s3:prefix": ["raw/*", "derived/*"]}}))
        stateful.raw_bucket.grant_read(api_role, "derived/*")  # GET /v1/drives(/{id}): track.json, detections.json
        # GET /v1/packs/*, /v1/voice/*: the public bucket's files through the API (no CloudFront on this account)
        stateful.public_bucket.grant_read(api_role, "packs/*")
        stateful.public_bucket.grant_read(api_role, "voice/*")
        api_role.add_to_policy(iam.PolicyStatement(
            actions=["s3:ListBucket"], resources=[stateful.public_bucket.bucket_arn],
            conditions={"StringLike": {"s3:prefix": ["packs/*", "voice/*"]}}))
        stateful.table.grant(api_role, "dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem",
                             "dynamodb:UpdateItem", "dynamodb:Scan")  # Scan: RUN# items for the one-run-at-a-time 409
        stateful.raw_bucket.grant_read(api_role, "raw/*")  # drive.json on complete
        self.state_machine.grant_start_execution(api_role)
        self.state_machine.grant_read(api_role)  # DescribeExecution + GetExecutionHistory for GET /v1/runs
        api_role.add_to_policy(iam.PolicyStatement(
            actions=["ssm:GetParameter"],
            # self.format_arn with keyword args: the earlier Arn.format(dict(...)) dropped resource_name (the dict's
            # snake_case keys are not read), so the grant was "...:parameter" and matched no parameter.
            resources=[self.format_arn(service="ssm", resource="parameter", resource_name=p.lstrip("/"),
                                       arn_format=ArnFormat.SLASH_RESOURCE_NAME)
                       for p in (PASSCODE_PARAM, LOGIN_PARAM, AUTH_SECRET_PARAM)]))
        api_role.add_to_policy(iam.PolicyStatement(
            actions=["kms:Decrypt"], resources=["*"],
            conditions={"StringEquals": {"kms:ViaService": f"ssm.{self.region}.amazonaws.com"}}))
        # POST /v1/route (Navigate, CONTRACTS §15): Amazon Location Routes v2. The resource mirrors the maps key's
        # `geo-maps` provider ARN (maps_stack.py); UNVERIFIED until the first deploy (AWS-MIGRATION §4).
        api_role.add_to_policy(iam.PolicyStatement(
            actions=["geo-routes:CalculateRoutes"],
            resources=[f"arn:aws:geo-routes:{self.region}::provider/default"]))
        api_fn = fn("Api", "sba.api.lambda_http.handler", 256, api_role,
                    {**base_env, "SBA_PIPELINE_ARN": self.state_machine.state_machine_arn,
                     "SBA_PASSCODE_PARAM": PASSCODE_PARAM, "SBA_LOGIN_PARAM": LOGIN_PARAM,
                     "SBA_AUTH_SECRET_PARAM": AUTH_SECRET_PARAM, "SBA_ROUTES": "aws"}, 29)

        self.http_api = apigw.HttpApi(self, "HttpApi", api_name="sba-api",
                                      default_integration=integ.HttpLambdaIntegration("ApiInt", api_fn))
        stage = self.http_api.default_stage.node.default_child
        stage.default_route_settings = apigw.CfnStage.RouteSettingsProperty(
            throttling_burst_limit=20, throttling_rate_limit=10)  # AWS-MIGRATION §5

        CfnOutput(self, "ScipySmokeFunction", value=self.scipy_smoke.function_name)
        CfnOutput(self, "PipelineArn", value=self.state_machine.state_machine_arn)
        CfnOutput(self, "ApiUrl", value=self.http_api.api_endpoint)
