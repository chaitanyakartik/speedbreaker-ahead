"""AWS adapters for the Tier 1 ports (STACK-LOCAL §5; AWS-MIGRATION §2). boto3 is imported lazily inside each
adapter, so the local stack (and `make prove`) never needs it installed."""
