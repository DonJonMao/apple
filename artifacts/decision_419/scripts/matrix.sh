set -u
python tools/decision_replay_419.py sign "$PROOF/after/sign" >"$RUN/logs/after-sign.log" 2>&1 &
python tools/decision_replay_419.py training "$PROOF/after/training" >"$RUN/logs/after-training.log" 2>&1 &
for spec in 'generate ordinary load failure' 'generate category session exercise no_protocol free mixed M01' 'generate W02 W05 W07 W11 W12 body W09' 'history plan1 plan12 order_plan turn drop short steady rise' 'history W01 W03 W04 W06 W08 W10 flat M04 M06' 'history single history rebound split within interrupted warmup partial unrelated'; do
 read -r mode name extra <<< "$spec"
 python tools/decision_replay_419.py "$mode" "$PROOF/after/web" --archive "$RUN/arch419" --cases "$name" $extra > "$RUN/logs/after-$name.log" 2>&1 &
done
wait
