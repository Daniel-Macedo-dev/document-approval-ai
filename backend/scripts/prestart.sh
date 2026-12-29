#! /usr/bin/env bash

set -e
set -x

# Run migrations
alembic upgrade head

# The tables of the job queue and of the graph checkpoints
python -m app.flow.setup

# Create initial data in DB
python app/initial_data.py

# Make the vectors of the policy passages that have none
python -m app.policies
