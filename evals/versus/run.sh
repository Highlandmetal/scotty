#!/bin/bash
# run.sh NAME ROBOT_DIR: both halves of the grade into ~/scotty-weekly-runs/versus/NAME.json
cd "$(dirname "$0")"; R=~/scotty-weekly-runs/versus; mkdir -p $R
[ -f $R/$1.cad.json ] || uv run --with build123d --with trimesh --with embreex --with rtree --with scipy python holes.py "$2" $R/$1.cad.json
nice -n 10 uv run --with mujoco --with trimesh --with python-fcl --with manifold3d --with scipy --with networkx --with shapely --with rtree python -W ignore versus.py "$2" $R/$1.json > $R/$1.log 2>&1
