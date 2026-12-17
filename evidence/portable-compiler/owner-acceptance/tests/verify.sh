set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
d=$(dirname "$0")
export PYTHONDONTWRITEBYTECODE=1
for c in 15ccada d40ad36 46ad777 a4252f8; do
  p="$d/$c"
  mkdir -p "$p"
  agent-github git show -s --format='%H %P %T %s' "$c" > "$p/commit"
  agent-github git diff --binary "$c^" "$c" > "$p/change.patch"
  agent-github git archive "$c" | tar -xf - -C "$p"
  cp -a --reflink=auto "$HOME/evidence/viper/checks/W1-PB-05-selection.uhxWvg/snapshot/lean/.lake" "$p/lean/"
  case $c in
   15ccada) mods='Portable.Certification.Batch Portable.Certification.Projection'; tests='batch projection' ;;
   d40ad36) mods='Portable.Certification.Sharing'; tests='uses sharing sharing_reference' ;;
   46ad777) mods='Portable.Certification.Scheduling'; tests='scheduling' ;;
   a4252f8) mods='Portable.Certification.Replay'; tests='sharing_replay graph_trace metric_reuse result_artifact retention plan' ;;
  esac
  (
   cd "$p"; export PYTHONPATH="$PWD/src:$PWD"
   (cd lean; lake build Batch StageProvenance MetricAddress Probe verifyPortableOutput $mods; lake env leanchecker -v $mods; lake env lean VerifyAxioms.lean)
   paths=()
   for name in $tests; do paths+=("tests/test_portable_$name.py"); done
   python -m pytest -q -p no:cacheprovider --junitxml="$p/tests.xml" "${paths[@]}"
   sha256sum commit change.patch tests.xml lean/.lake/build/bin/verifyPortableOutput > replay.sha256
  ) > "$p/results.log" 2>&1
  tail -3 "$p/results.log"
done
