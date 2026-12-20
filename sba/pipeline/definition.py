"""THE ordered list of pipeline steps (STACK-LOCAL §0 rule 2, §3.3). The local runner executes it in-process; the AWS
CDK chain mirrors it by hand and a test keeps the Task names equal."""
STEPS = ["detect", "merge", "publish", "finish"]
FAILURE_STEP = "mark_failed"
