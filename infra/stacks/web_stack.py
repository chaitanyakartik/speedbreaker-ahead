"""SbaWeb: one CloudFront domain over the public bucket (OAC) and the HTTP API (AWS-MIGRATION §3.5)."""
from aws_cdk import CfnOutput, Duration, Fn, Stack
from aws_cdk import aws_cloudfront as cf
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_location as location
from aws_cdk import aws_s3 as s3
from constructs import Construct

SPA_REWRITE = """function handler(event) {
  var r = event.request;
  if (r.uri.indexOf('.') === -1) { r.uri = '/index.html'; }
  return r;
}"""


class WebStack(Stack):
    def __init__(self, scope: Construct, cid: str, *, stateful, compute, **kw) -> None:
        super().__init__(scope, cid, **kw)
        # Imported by name: the OAC read grant lives in SbaStateful (see the comment there), so no cycle.
        bucket = s3.Bucket.from_bucket_name(self, "PublicRef", stateful.public_bucket.bucket_name)
        static_origin = origins.S3BucketOrigin.with_origin_access_control(bucket)
        app_origin = origins.S3BucketOrigin.with_origin_access_control(bucket, origin_path="/app")
        api_domain = Fn.select(2, Fn.split("/", compute.http_api.api_endpoint))
        api_origin = origins.HttpOrigin(api_domain, protocol_policy=cf.OriginProtocolPolicy.HTTPS_ONLY)

        short = cf.CachePolicy(self, "Short", default_ttl=Duration.seconds(60), max_ttl=Duration.seconds(60),
                               min_ttl=Duration.seconds(0))
        rewrite = cf.Function(self, "SpaRewrite", code=cf.FunctionCode.from_inline(SPA_REWRITE),
                              runtime=cf.FunctionRuntime.JS_2_0)
        static = cf.BehaviorOptions(origin=static_origin, cache_policy=short,
                                    viewer_protocol_policy=cf.ViewerProtocolPolicy.REDIRECT_TO_HTTPS)
        self.distribution = cf.Distribution(
            self, "Cdn", comment="speedbreaker-ahead",
            default_behavior=cf.BehaviorOptions(
                origin=app_origin, viewer_protocol_policy=cf.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                cache_policy=cf.CachePolicy.CACHING_OPTIMIZED,
                function_associations=[cf.FunctionAssociation(function=rewrite,
                                                              event_type=cf.FunctionEventType.VIEWER_REQUEST)]),
            additional_behaviors={
                "/v1/*": cf.BehaviorOptions(
                    origin=api_origin, allowed_methods=cf.AllowedMethods.ALLOW_ALL,
                    cache_policy=cf.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cf.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                    viewer_protocol_policy=cf.ViewerProtocolPolicy.HTTPS_ONLY),
                "/packs/*": static, "/voice/*": static, "/replay/*": static,
            },
            default_root_object="index.html",
            price_class=cf.PriceClass.PRICE_CLASS_200,
        )
        CfnOutput(self, "CloudFrontDomain", value=self.distribution.distribution_domain_name)

        # Amazon Location Service Maps (v2, API key): tiles + style only, only from our own pages (owner 2026-12-18).
        # The key value is public by design (it ships in the web bundle); the referer + action restrictions are the guard.
        # Fetch it with: aws location describe-key --key-name sba-maps --query Key --output text
        location.CfnAPIKey(
            self, "MapsKey", key_name="sba-maps", no_expiry=True,
            description="Speed-Breaker Ahead web map tiles",
            restrictions=location.CfnAPIKey.ApiKeyRestrictionsProperty(
                allow_actions=["geo-maps:GetTile", "geo-maps:GetStaticMap"],
                allow_resources=[f"arn:aws:geo-maps:{self.region}::provider/default"],
                allow_referers=[f"https://{self.distribution.distribution_domain_name}/*",
                                "https://*.ngrok-free.app/*", "http://localhost:*/*", "http://127.0.0.1:*/*"]),
        )
        CfnOutput(self, "MapsKeyName", value="sba-maps")
