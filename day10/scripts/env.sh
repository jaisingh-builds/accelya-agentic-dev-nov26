# Day 10 shell setup. Run from the repo root in every new terminal:
#     source day10/scripts/env.sh <your-id>
# Everything Day 9 exports (the estate: batch, container, events + model), plus the capstone's analytics layer:
#   S10 DB10 WG10   the m10 stack, its Glue database and Athena workgroup
. day9/scripts/env.sh "$1" || return 1 2>/dev/null
export S10="accelya-m10-${L}" DB10="accelya_m10_${L//-/_}" WG10="accelya-m10-${L}"
echo "capstone:  $S10  DB10=$DB10  WG10=$WG10"
