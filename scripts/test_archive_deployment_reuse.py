"""Exercise the actual workflow's shell dispatch loop, without API calls."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

MOCK=r'''
git() {
  case "$1" in
    fetch) return 0;;
    rev-parse) echo same;;
    *) return 1;;
  esac
}
sleep(){ :; }
gh() {
  if [[ "$1 $2" == "run list" ]]; then
    if [[ -f "$MOCK_DIR/second" ]]; then cat "$MOCK_DIR/rows2"; else cat "$MOCK_DIR/rows1"; fi
  elif [[ "$1 $2" == "workflow run" ]]; then
    printf '%s\n' "$*" >> "$MOCK_DIR/dispatched"
    touch "$MOCK_DIR/second"
  elif [[ "$1 $2" == "run watch" ]]; then
    return 0
  elif [[ "$1 $2" == "run view" ]]; then
    if [[ "$3" == 101 && "$FAIL_FIRST" == true ]]; then
      printf '%s\n' '{"status":"completed","conclusion":"failure","headSha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","jobs":[{"steps":[{"name":"Deploy manually with the GitHub Pages action","conclusion":"skipped"},{"name":"Deploy to GitHub Pages","conclusion":"failure"}]}]}'
    else
      echo '{"status":"completed","conclusion":"success"}'
    fi
  elif [[ "$1" == "api" ]]; then
    [[ "$MOCK_STATUS" != "transport" ]] || return 1
    echo "$MOCK_STATUS"
  else
    return 99
  fi
}
'''


class DeployReuse(unittest.TestCase):
    def workflow(self):
        p=Path(__file__).resolve().parents[1]/".github/workflows/archive-correction.yml"
        # Under a local isolated test put the same production file here.
        s=p.read_text()
        start=s.index("          source scripts/pages_retry_gate.sh")
        end=s.index('          verified=false',start)
        return s[start:end]
    def run_case(self, first, attempt, fail=False, status="deployment_failed"):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            def row(i,attempt):
                return {"databaseId":i,"displayTitle":f"Publish NIGHT SIGNAL 2026-12-01 archive-42-{attempt}"}
            rows=[row(101,1)] if first=="single" else ([row(101,1),row(103,1)] if first=="duplicate" else ([{"databaseId": i, "displayTitle": "unrelated"} for i in range(100)] if first=="truncated" else []))
            (p/"rows1").write_text(json.dumps(rows));(p/"rows2").write_text(json.dumps(rows+[row(102,2)]))
            env={**os.environ,"MOCK_DIR":str(p),"GITHUB_RUN_ID":"42","GITHUB_RUN_ATTEMPT":str(attempt),
                 "LATEST_ISSUE":"2026-12-01","tree":"test-tree","FAIL_FIRST":str(fail).lower(), "MOCK_STATUS":status, "GITHUB_REPOSITORY":"test/repo"}
            result=subprocess.run(["bash","-c","set -euo pipefail\n"+MOCK+self.workflow()],env=env,
                                  text=True,capture_output=True)
            log=(p/"dispatched").read_text().splitlines() if (p/"dispatched").exists() else []
            return result.returncode,log
    def test_reader_only_retry_reuses_successful_pages(self):
        self.assertEqual(self.run_case("single",2),(0,[]))
    def test_first_failure_no_second_on_initial_attempt(self):
        code,log=self.run_case("single",1,True)
        self.assertNotEqual(code,0);self.assertEqual(log,[])
    def test_one_confirmed_failure_recovery(self):
        code,log=self.run_case("single",2,True)
        self.assertEqual(code,0);self.assertEqual(len(log),1)
        self.assertIn("request_id=archive-42-2",log[0])
    def test_accepted_or_uncertain_pages_request_never_redispatched(self):
        for status in ("deployment_queued","deployment_in_progress","transport","unknown"):
            code,log=self.run_case("single",2,True,status)
            self.assertNotEqual(code,0);self.assertEqual(log,[])

    def test_late_pages_success_goes_to_reader_verification_without_post(self):
        self.assertEqual(self.run_case("single",2,True,"succeed"),(0,[]))

    def test_ambiguous_duplicate_is_rejected(self):
        code,log=self.run_case("duplicate",2)
        self.assertNotEqual(code,0);self.assertEqual(log,[])

    def test_truncated_lookup_blocks_uncertain_dispatch(self):
        code,log=self.run_case("truncated",2)
        self.assertNotEqual(code,0);self.assertEqual(log,[])

if __name__=="__main__":
    unittest.main()
