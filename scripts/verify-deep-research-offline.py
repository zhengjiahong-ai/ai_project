"""Run the complete offline research suite with exclusive, reproducible evidence.

Each run uses a new directory. A baseline JUnit must retain every previously
collected research module and test identity; a same-file replacement must not
silently remove older coverage.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_snapshot(root):
    paths = {p for part in ('services', 'llm', 'core', 'api', 'routes', 'schemas', 'tests')
             for p in (root / 'ai-service-python' / part).rglob('*.py')}
    paths.add(root / 'ai-service-python/pytest.ini')
    return {p.relative_to(root).as_posix(): sha(p) for p in sorted(paths)}


def junit_modules(path):
    modules = set()
    for case in ET.parse(path).iter('testcase'):
        module = next((v for v in case.get('classname', '').split('.')
                       if v.startswith('test_deep_research')), None)
        if module:
            modules.add(module + '.py')
    return modules


def junit_case_ids(path):
    result=set()
    for case in ET.parse(path).iter('testcase'):
        parts=case.get('classname','').split('.')
        start=next((i for i,value in enumerate(parts) if value.startswith('test_deep_research')),None)
        if start is not None:
            result.add('.'.join(parts[start:])+'::'+case.get('name',''))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--baseline-junit', required=True, type=Path)
    parser.add_argument('--fixture-root', type=Path,
                        help='Place only pytest fixtures on this volume; keep logs and evidence in the repository.')
    parser.add_argument('--diagnostic-timeout', type=int, default=0,
                        help='Dump slow-test thread stacks after N seconds; does not fail or stop a test.')
    args = parser.parse_args()
    if args.diagnostic_timeout and not 5 <= args.diagnostic_timeout <= 600:
        parser.error('Diagnostic timeout must be0 or5..600 seconds')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', args.run_id):
        parser.error('Invalid run ID')
    root = Path(__file__).resolve().parents[1]
    baseline = args.baseline_junit.resolve(strict=True)
    tests = root / 'ai-service-python/tests'
    expected = {p.name for p in tests.glob('test_deep_research*.py')}
    prior = junit_modules(baseline)
    prior_cases = junit_case_ids(baseline)
    if not expected or not prior or not prior_cases or prior - expected:
        parser.error('Missing baseline research modules: ' + str(sorted(prior - expected)))
    work = root / 'tmp' / ('research-offline-' + args.run_id)
    evidence = root / 'docs/deep-research-evidence' / (args.run_id + '.json')
    if evidence.exists():
        parser.error('Evidence already exists; choose a new run ID')
    if work.exists():
        parser.error('Run directory already exists; choose a new run ID')
    fixture_work = work
    if args.fixture_root is not None:
        fixture_root = args.fixture_root.resolve(strict=True)
        if not fixture_root.is_dir():
            parser.error('Fixture root must be an existing directory')
        # Fixtures can create deeply nested paths. Keep the run ID in the
        # repository evidence, and give the disposable external tree a short name.
        fixture_work = Path(tempfile.mkdtemp(prefix='pxr-', dir=fixture_root))
    work.mkdir(exist_ok=False)
    before = source_snapshot(root)
    pytest_args = [str(tests), '-q', '-m', 'not live_llm', '--basetemp', str(fixture_work / 'pytest'),
                   '--junitxml', str(work / 'junit.xml'), '--durations=12']
    if args.diagnostic_timeout:
        pytest_args += ['-o', 'faulthandler_timeout=' + str(args.diagnostic_timeout),
                        '-o', 'faulthandler_exit_on_timeout=false']
    inputs = {'args': pytest_args, 'modules': sorted(expected), 'sourceBefore': before,
              'baselineCaseIds': sorted(prior_cases),
              'baselineJUnit': str(baseline), 'baselineSha256': sha(baseline),
              'runnerSha256': sha(Path(__file__)),
              'sourceCommit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()}
    with (work / 'inputs.json').open('x', encoding='utf8') as out:
        json.dump(inputs, out, ensure_ascii=False, indent=2)
    bootstrap = '''import json,sys,pytest
from pathlib import Path
v=json.loads(Path(sys.argv[1]).read_text(encoding='utf8'));expected=set(v['modules'])
class ResearchOnly:
 def pytest_ignore_collect(self,collection_path,config):
  if collection_path.suffix=='.py' and collection_path.name.startswith('test_') and collection_path.name not in expected:return True
 def pytest_collection_finish(self,session):
  actual={item.path.name for item in session.items}
  cases=set()
  for item in session.items:
   classes=[node.name for node in item.listchain() if isinstance(node,pytest.Class)]
   cases.add('.'.join([item.path.stem,*classes])+'::'+item.name)
  missing=set(v['baselineCaseIds'])-cases
  with Path(sys.argv[1]).with_name('collection.json').open('x',encoding='utf8') as out:
   json.dump({'modules':sorted(actual),'caseIds':sorted(cases)},out)
  if actual!=expected:raise pytest.UsageError('Frozen module collection changed: '+str(actual^expected))
  if missing:raise pytest.UsageError('Baseline test identities removed: '+str(sorted(missing)))
  print('Verified all '+str(len(actual))+' frozen research modules',flush=True)
sys.exit(pytest.main(v['args'],plugins=[ResearchOnly()]))
'''
    started = time.monotonic()
    with (work / 'pytest.log').open('x', encoding='utf8') as out:
        result = subprocess.run([sys.executable, '-u', '-X', 'utf8', '-c', bootstrap,
                                 str(work / 'inputs.json')], cwd=root, stdout=out, stderr=subprocess.STDOUT)
    after = source_snapshot(root)
    suites = list(ET.parse(work / 'junit.xml').iter('testsuite')) if (work / 'junit.xml').exists() else []
    counts = {k: sum(int(s.get(k, '0')) for s in suites) for k in ('tests', 'failures', 'errors', 'skipped')}
    collected = junit_modules(work / 'junit.xml') if suites else set()
    collected_cases = junit_case_ids(work / 'junit.xml') if suites else set()
    collection_path = work / 'collection.json'
    observed_cases = collected_cases if collected_cases else (
        set(json.loads(collection_path.read_text(encoding='utf8'))['caseIds']) if collection_path.exists() else None)
    missing_cases = sorted(prior_cases-observed_cases) if observed_cases is not None else None
    log = (work / 'pytest.log').read_text(encoding='utf8')
    runner_unchanged = sha(Path(__file__)) == inputs['runnerSha256']
    success = (result.returncode == 0 and before == after and runner_unchanged and collected == expected
               and counts['tests'] > 0 and counts['failures'] == counts['errors'] == counts['skipped'] == 0
               and prior_cases.issubset(collected_cases))
    proof = {'sourceCommit': inputs['sourceCommit'], 'runId': args.run_id,
             'exitCode': result.returncode, 'verified': success, **counts,
             'modules': len(expected), 'baselineModules': len(prior),
             'addedModules': sorted(expected - prior), 'removedModules': sorted(prior - expected),
             'baselineCases': len(prior_cases),
             'retainedBaselineCases': len(prior_cases & observed_cases) if observed_cases is not None else None,
             'missingBaselineCases': missing_cases,
             'sourceUnchanged': before == after, 'sourceSha256': before,
             'elapsedSeconds': round(time.monotonic() - started, 2),
             'summary': log.strip().splitlines()[-1] if log.strip() else '',
             'artifacts': {p.relative_to(root).as_posix(): sha(p)
                           for p in work.iterdir() if p.is_file()},
             'runner': {'path': Path(__file__).relative_to(root).as_posix(), 'sha256': inputs['runnerSha256']},
             'runnerUnchanged': runner_unchanged,
             'excludedMarker': 'live_llm', 'scientificContentAccepted': False,
             'boundary': 'Complete current offline research regression only; not real generation, Provider cost/quality, independent scientific acceptance or full product release.'}
    if before != after:
        proof['changedInputs'] = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    with evidence.open('x', encoding='utf8') as out:
        json.dump(proof, out, ensure_ascii=False, indent=2)
    summary = {k: v for k, v in proof.items()
               if k not in {'sourceSha256', 'artifacts', 'missingBaselineCases', 'addedModules', 'removedModules'}}
    summary.update(addedModuleCount=len(expected-prior), removedModuleCount=len(prior-expected))
    summary['missingBaselineCaseCount'] = len(missing_cases) if missing_cases is not None else None
    print(json.dumps(summary, ensure_ascii=False))
    print(log[-4000:])
    return 0 if success else 1


if __name__ == '__main__':
    import os
    if os.name == 'nt':
        import ctypes
        # Keep idle sleep from interrupting a frozen verification candidate.
        # This thread-owned request expires on exit; no power plan is changed.
        if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000001):
            raise RuntimeError('Could not establish temporary verification wake request')
    try:
        raise SystemExit(main())
    finally:
        if os.name == 'nt':
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
