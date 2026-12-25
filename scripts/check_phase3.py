"""Run a real, explicitly budgeted workflow against the existing validation library."""
import argparse
import json
from pathlib import Path
import time
from maintidoc.config import PROJECT_ROOT
from maintidoc.contracts import QuestionRequest
from maintidoc.workflow import ControlledWorkflow
from maintidoc.workflow_contracts import Principal, WorkflowLimits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=60)
    parser.add_argument('--output', type=Path, default=PROJECT_ROOT / 'docs/reports/phase-03-real-default.json')
    args = parser.parse_args()
    started = time.monotonic()
    limits = WorkflowLimits(seconds=args.seconds)
    with ControlledWorkflow(PROJECT_ROOT / 'data/phase2-validation', PROJECT_ROOT / 'data/phase3-validation', limits=limits) as flow:
        result = flow.start(QuestionRequest(question='Que signifie le code AL-01 ?', equipment='SAN-LAB-2000',
                            document_ids=['SAN-MAN-001'], model='qwen3:8b'),
                            Principal(subject='smoke', session_id='phase3-real-check-20261119', groups=['san-demo']))
        report = {k: result.get(k) for k in ('run_id','request','execution','elapsed','calls','error','response','trace','versions')}
        report.update(wall_seconds=round(time.monotonic()-started,2), profile=f'explicit-{args.seconds:g}s',
                      limits=limits.model_dump(), recorded_date='2026-11-19',
                      scope='Un scénario du manuel fictif ; contrôle automatique faillible, sans revue humaine indépendante.')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__': main()
