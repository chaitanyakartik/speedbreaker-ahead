"""SbaStateful: raw bucket, public bucket, the single DynamoDB table, budget (AWS-MIGRATION §2, §3, §5)."""
from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from constructs import Construct


class StatefulStack(Stack):
    def __init__(self, scope: Construct, cid: str, *, budget_email: str | None = None, **kw) -> None:
        super().__init__(scope, cid, **kw)
        common = dict(
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            removal_policy=RemovalPolicy.DESTROY,  # teardown after results (AWS-MIGRATION §5)
            auto_delete_objects=True,
            lifecycle_rules=[s3.LifecycleRule(abort_incomplete_multipart_upload_after=Duration.days(1))],
        )
        # Private raw bucket: the phone PUTs 60 s chunks by presigned URL (AWS-MIGRATION §3.4).
        self.raw_bucket = s3.Bucket(
            self, "Raw", enforce_ssl=True,
            cors=[s3.CorsRule(allowed_methods=[s3.HttpMethods.PUT], allowed_origins=["*"],
                              allowed_headers=["Content-Type"], max_age=3000)],
            **common,
        )
        # Public bucket stays private; CloudFront reads it through OAC. The grant names "any distribution in this
        # account" rather than the SbaWeb distribution: naming it would make a cross-stack cycle, and a second bucket
        # policy in SbaWeb would overwrite this one (auto-delete needs it). One account, one distribution: accepted.
        self.public_bucket = s3.Bucket(self, "Public", enforce_ssl=True, **common)
        self.public_bucket.add_to_resource_policy(iam.PolicyStatement(
            sid="CloudFrontOAC", actions=["s3:GetObject"], resources=[self.public_bucket.arn_for_objects("*")],
            principals=[iam.ServicePrincipal("cloudfront.amazonaws.com")],
            conditions={"ArnLike": {"AWS:SourceArn": f"arn:{self.partition}:cloudfront::{self.account}:distribution/*"}}))
        # One table, the same pk/sk strings as the local SQLite store (STACK-LOCAL §4.2).
        self.table = ddb.Table(
            self, "Table", table_name="sba",
            partition_key=ddb.Attribute(name="pk", type=ddb.AttributeType.STRING),
            sort_key=ddb.Attribute(name="sk", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",  # RUN items only
            removal_policy=RemovalPolicy.DESTROY,
        )
        if budget_email:
            # Credits excluded, or alerts stay silent while credits pay (AWS-MIGRATION §5).
            budgets.CfnBudget(
                self, "Budget",
                budget=budgets.CfnBudget.BudgetDataProperty(
                    budget_type="COST", time_unit="MONTHLY",
                    budget_limit=budgets.CfnBudget.SpendProperty(amount=10, unit="USD"),
                    cost_types=budgets.CfnBudget.CostTypesProperty(include_credit=False, include_refund=False),
                ),
                notifications_with_subscribers=[
                    budgets.CfnBudget.NotificationWithSubscribersProperty(
                        notification=budgets.CfnBudget.NotificationProperty(
                            comparison_operator="GREATER_THAN", notification_type="ACTUAL",
                            threshold=amt, threshold_type="ABSOLUTE_VALUE"),
                        subscribers=[budgets.CfnBudget.SubscriberProperty(address=budget_email,
                                                                          subscription_type="EMAIL")])
                    for amt in (5, 8, 10)  # owner 2026-12-18: $10/month, alerts at 50/80/100%
                ],
            )
        CfnOutput(self, "RawBucketName", value=self.raw_bucket.bucket_name)
        CfnOutput(self, "PublicBucketName", value=self.public_bucket.bucket_name)
        CfnOutput(self, "TableName", value=self.table.table_name)
