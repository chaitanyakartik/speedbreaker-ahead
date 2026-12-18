"""SbaMaps: the Amazon Location Service Maps (v2) API key for the web map (owner 2026-12-18).

Its own stack so it does not depend on SbaWeb (CloudFront is blocked until the account is verified; the web app is on
Amplify Hosting meanwhile, tools/amplify_deploy.sh). The key value is public by design (it ships in the web bundle); the
action + referer restrictions are the guard. Fetch it with:
  aws location describe-key --key-name sba-maps --query Key --output text
"""
from aws_cdk import CfnOutput, Stack
from aws_cdk import aws_location as location
from constructs import Construct

REFERERS = [
    # Only this app's Amplify domain: a wildcard would let any Amplify-hosted site bill tiles to this account. Add the
    # SbaWeb CloudFront domain here once CloudFront is allowed.
    "https://main.d1ffa2n9l81sv7.amplifyapp.com/*",
    "https://*.ngrok-free.app/*",     # laptop preview over ngrok
    "http://localhost:*/*", "http://127.0.0.1:*/*",
]


class MapsStack(Stack):
    def __init__(self, scope: Construct, cid: str, **kw) -> None:
        super().__init__(scope, cid, **kw)
        location.CfnAPIKey(
            self, "MapsKey", key_name="sba-maps", no_expiry=True, description="Speed-Breaker Ahead web map tiles",
            restrictions=location.CfnAPIKey.ApiKeyRestrictionsProperty(
                allow_actions=["geo-maps:GetTile", "geo-maps:GetStaticMap"],
                allow_resources=[f"arn:aws:geo-maps:{self.region}::provider/default"],
                allow_referers=REFERERS),
        )
        CfnOutput(self, "MapsKeyName", value="sba-maps")
