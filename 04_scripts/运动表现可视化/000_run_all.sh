#!/bin/bash
set -e

python3 "/Users/gongbaoming/Library/CloudStorage/OneDrive-个人/body_building/04_scripts/运动表现可视化/001_generate_yaml_from_record.py"
python3 "/Users/gongbaoming/Library/CloudStorage/OneDrive-个人/body_building/04_scripts/运动表现可视化/002_yaml_to_performance.py"
python3 "/Users/gongbaoming/Library/CloudStorage/OneDrive-个人/body_building/04_scripts/运动表现可视化/003_sum_performance.py"