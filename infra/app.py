#!/usr/bin/env python3
"""CDK app (AWS-MIGRATION §3). Stacks: SbaStateful, SbaCompute, SbaWeb, SbaMaps (Location API key), all in ap-south-1.

This file is synthesised (`make synth-cdk`) with no AWS credentials. Deploying is the owner's job (AWS-MIGRATION §6).
The budget email comes from `-c budgetEmail=...` or SBA_BUDGET_EMAIL (gitignored .env.aws); never from cdk.context.json.
"""
import os

import aws_cdk as cdk

from stacks.compute_stack import ComputeStack
from stacks.maps_stack import MapsStack
from stacks.stateful_stack import StatefulStack
from stacks.web_stack import WebStack

app = cdk.App()
# Account is left to the CLI profile at deploy time; synth needs none (env-agnostic except the region).
env = cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region="ap-south-1")
budget_email = app.node.try_get_context("budgetEmail") or os.environ.get("SBA_BUDGET_EMAIL") or None

stateful = StatefulStack(app, "SbaStateful", env=env, budget_email=budget_email)
compute = ComputeStack(app, "SbaCompute", env=env, stateful=stateful)
WebStack(app, "SbaWeb", env=env, stateful=stateful, compute=compute)
MapsStack(app, "SbaMaps", env=env)
cdk.Tags.of(app).add("project", "speedbreaker-ahead")
app.synth()
