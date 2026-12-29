#! /usr/bin/env bash

set -e
set -x

# Run migrations
alembic upgrade head

# Create initial data in DB
python app/initial_data.py

# Make the vectors of the policy passages that have none
python -m app.policies
