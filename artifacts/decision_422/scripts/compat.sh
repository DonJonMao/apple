set -eu
for v in 417 418 419 420 421;do
 python tools/decision_compat_419.py "$PROOF/compat/$v/reopened" "$RUN/sealed-$v" --previous "$PROOF/compat/$v/old"
done
echo ok > "$RUN/logs/compat.rc"
