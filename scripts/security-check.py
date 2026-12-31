#!/usr/bin/env python3
"""Blocking security checks. Never contacts a cluster or receives deployment credentials."""
import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import yaml

ROOT = Path(__file__).resolve().parents[1]
SEVERITIES = {'HIGH', 'CRITICAL'}


def command(args, *, cwd=ROOT, timeout=600):
    result = subprocess.run(args, cwd=cwd, text=True, capture_output=True, timeout=timeout)
    return result


def required(args, **kwargs):
    result = command(args, **kwargs)
    if result.returncode:
        raise RuntimeError(args[0] + ' failed (exit ' + str(result.returncode) + '); see sanitized reports')
    return result


def semgrep_blocked(result):
    extra = result.get('extra', {})
    metadata = extra.get('metadata', {})
    try:
        score = float(metadata.get('security-severity', 0))
    except (ValueError, TypeError):
        score = 0
    return (extra.get('severity') == 'ERROR' or score >= 7 or
            str(metadata.get('impact', '')).upper() in SEVERITIES or
            str(metadata.get('severity', '')).upper() in SEVERITIES)


def snapshot(destination):
    # No ignored configs, private keys, symlinks or .git are copied to scanners/builds.
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('distro_checks', ROOT / 'scripts/check.py')
    checks = module_from_spec(spec)
    spec.loader.exec_module(checks)
    for path in checks.files():
        source = ROOT / path
        if checks.protected(path) or source.is_symlink() or any((ROOT / Path(*path.parts[:i])).is_symlink() for i in range(1, len(path.parts))):
            continue
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def normalize_resources(directory):
    for path in directory.glob('*.yaml'):
        documents = []
        for doc in yaml.safe_load_all(path.read_text()):
            if isinstance(doc, list): documents.extend(doc)
            elif isinstance(doc, dict) and doc.get('kind') == 'List': documents.extend(doc['items'])
            elif doc: documents.append(doc)
        documents = [d for d in documents if d.get('kind') != 'Secret']
        path.write_text(yaml.safe_dump_all(documents, sort_keys=False))


def scan_sast(source, reports):
    with tempfile.TemporaryDirectory(prefix='distro-semgrep-') as private:
        raw = Path(private) / 'semgrep-private.json'
        result = command(['semgrep', 'scan', '--strict', '--config', 'p/security-audit',
                          '--config', str(source / 'security/semgrep.yml'), '--metrics=off',
                          '--disable-version-check', '--json', '--output', str(raw),
                          'src', 'Alerts', 'public/Distro-space', 'public/TechSupport'], cwd=source)
        if result.returncode not in (0, 1) or not raw.exists():
            raise RuntimeError('Semgrep execution failed')
        data = json.loads(raw.read_text())
        summary = [{'rule': f['check_id'], 'path': f['path'], 'line': f['start']['line'],
                    'blocking': semgrep_blocked(f)} for f in data.get('results', [])]
        (reports / 'semgrep.json').write_text(json.dumps(summary, indent=2))
        raw.unlink()
        if data.get('errors') or any(f['blocking'] for f in summary):
            raise RuntimeError('Semgrep reported blocking findings or incomplete analysis')

def scan_secrets(reports):
    with tempfile.TemporaryDirectory(prefix='distro-gitleaks-') as tmp:
        raw = Path(tmp) / 'redacted.json'
        result = command(['gitleaks', 'git', '--config', str(ROOT / 'security/gitleaks.toml'), '--redact=100', '--no-banner', '--report-format', 'json',
                          '--report-path', str(raw), str(ROOT)])
        findings = json.loads(raw.read_text()) if raw.exists() else []
        summary = [{'rule': x.get('RuleID'), 'file': x.get('File'), 'line': x.get('StartLine')} for x in findings]
        (reports / 'gitleaks.json').write_text(json.dumps(summary, indent=2))
        if result.returncode or findings:
            raise RuntimeError('Gitleaks found possible secrets or failed')


def trivy_check(args, report, label):
    result = command(args)
    report.with_suffix('.log').write_text(result.stderr)
    high = critical = 0
    parsed = False
    if report.exists():
        try:
            data = json.loads(report.read_text())
            parsed = isinstance(data, dict) and 'Results' in data
            for resource in data.get('Results', []):
                for field in ['Vulnerabilities', 'Misconfigurations']:
                    for finding in resource.get(field, []) or []:
                        if finding.get('Severity') == 'HIGH': high += 1
                        if finding.get('Severity') == 'CRITICAL': critical += 1
        except (ValueError, TypeError, AttributeError):
            parsed = False
    if high or critical:
        state = 'findings'
    elif result.returncode or not parsed:
        state = 'scanner_error'
    else:
        state = 'pass'
    status = {'label': label, 'state': state, 'exit_code': result.returncode,
              'high': high, 'critical': critical}
    report.with_suffix('.status.json').write_text(json.dumps(status, indent=2))
    print(label + ': ' + state + ' HIGH=' + str(high) + ' CRITICAL=' + str(critical), flush=True)
    return state == 'pass'


def scan_iac(source, rendered, reports):
    failures = []
    for name, kind, target, scanners in [
        ('trivy-iac', 'config', source, []),
        ('trivy-rendered', 'config', rendered, []),
        ('trivy-dependencies', 'fs', source, ['--scanners', 'vuln'])]:
        report = reports / (name + '.json')
        args = ['trivy', kind] + scanners + ['--severity', 'HIGH,CRITICAL', '--exit-code', '1',
                '--format', 'json', '--output', str(report), str(target)]
        if not trivy_check(args, report, name): failures.append(name)
    result = command(['ansible-lint', '-c', str(source / 'security/ansible-lint.yml'),
                      'ansible/site.yml', 'ansible/deploy.yml', 'ansible/harden.yml', 'ansible/validate.yml'], cwd=source)
    # Source snapshot contains no live inventory or credentials.
    (reports / 'ansible-lint.txt').write_text(result.stdout + result.stderr)
    if result.returncode: failures.append('mandatory Ansible rules')
    for path in sorted(rendered.glob('*.yaml')):
        result = command(['kubeconform', '-strict', '-summary', '-kubernetes-version', '1.31.5', str(path)])
        (reports / (path.stem + '-schema.txt')).write_text(result.stdout + result.stderr)
        if result.returncode: failures.append(path.name + ' schema')
    if failures: raise RuntimeError(', '.join(failures))


def scan_images(work, reports):
    context = work / 'image-context'
    required(['python3', str(ROOT / 'scripts/prepare-build-context.py'), '--output', str(context), '--include-telegram'])
    failed = []
    for name in ['php', 'nginx', 'telegrambot', 'redis']:
        image = 'distro-security:' + name
        result = command(['docker', 'build', '--pull', '-f', str(context / ('Dockerfile.' + name)), '-t', image, str(context)], timeout=1200)
        (reports / ('build-' + name + '.log')).write_text(result.stdout + result.stderr)
        if result.returncode:
            failed.append(name + ' build'); continue
        smoke = command(['python3', 'scripts/smoke-image.py', name, image], timeout=300)
        (reports / ('smoke-' + name + '.log')).write_text(smoke.stdout + smoke.stderr)
        if smoke.returncode: failed.append(name + ' smoke test')
        report = reports / ('trivy-image-' + name + '.json')
        args = ['trivy', 'image', '--image-src', 'docker', '--scanners', 'vuln',
                '--severity', 'HIGH,CRITICAL', '--exit-code', '1', '--format', 'json', '--output', str(report), image]
        if not trivy_check(args, report, name): failed.append(name)
    if failed: raise RuntimeError(', '.join(failed))


def scan_policies(rendered, reports):
    failed = []
    for name, args in [
        ('policy-tests', ['python3', 'scripts/test-security.py']),
        ('runtime-render', ['python3', 'scripts/render-security-runtime.py', '--output', str(reports / 'runtime-drafts')])]:
        result = command(args)
        (reports / (name + '.txt')).write_text(result.stdout + result.stderr)
        if result.returncode: failed.append(name)
    for path in sorted(rendered.glob('*.yaml')):
        result = command(['kyverno', 'apply', 'security/kyverno/workload-baseline.yaml', '-r', str(path), '--remove-color'])
        (reports / (path.stem + '-kyverno.txt')).write_text(result.stdout + result.stderr)
        if result.returncode: failed.append('Kyverno ' + path.name)
    values = yaml.safe_load((ROOT / 'security/falco/values.yaml').read_text())
    rules = reports / 'falco-rules.yaml'
    rules.write_text(values['customRules']['distro-rules.yaml'])
    result = command(['docker', 'run', '--rm', '--network', 'none', '--cap-drop=ALL',
              '--security-opt=no-new-privileges', '--entrypoint', '/usr/bin/falco', '-v', str(rules) + ':/rules.yaml:ro',
              'falcosecurity/falco:0.45.2', '--validate', '/rules.yaml'])
    (reports / 'falco-validation.txt').write_text(result.stdout + result.stderr)
    if result.returncode: failed.append('Falco rules')
    if failed: raise RuntimeError(', '.join(failed))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--reports', type=Path, default=ROOT / 'artifacts/security')
    parser.add_argument('--only', choices=['sast', 'secrets', 'iac', 'images', 'policies'])
    args = parser.parse_args()
    reports = args.reports.resolve()
    reports.mkdir(parents=True, exist_ok=True)
    failures = []
    with tempfile.TemporaryDirectory(prefix='distro-security-') as tmp:
        work = Path(tmp)
        source = work / 'source'; source.mkdir()
        snapshot(source)
        rendered = work / 'rendered'; rendered.mkdir()
        if args.only in (None, 'iac', 'policies'):
            required(['ansible-playbook', '-i', 'localhost,', 'ansible/validate.yml', '-e',
                      'distro_security_render_dir=' + str(rendered)])
            normalize_resources(rendered)
            if len(list(rendered.glob('*.yaml'))) != 3:
                raise RuntimeError('Expected all three deployment fixture modes')
        groups = {'sast': lambda: scan_sast(source, reports), 'secrets': lambda: scan_secrets(reports),
                  'iac': lambda: scan_iac(source, rendered, reports),
                  'images': lambda: scan_images(work, reports), 'policies': lambda: scan_policies(rendered, reports)}
        for name, run in groups.items():
            if args.only and args.only != name: continue
            try:
                run(); print(name + ': PASS', flush=True)
            except Exception as exc:
                failures.append(name)
                print(name + ': FAIL: ' + str(exc), flush=True)
    (reports / 'summary.json').write_text(json.dumps({'failed': failures}, indent=2))
    return bool(failures)

if __name__ == '__main__':
    raise SystemExit(main())
