"""PostgreSQL-only provisioning safety invariants (no real cluster)."""
from pathlib import Path
import unittest
import yaml
ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / 'ansible/roles/distro'

def tasks(name):
    return yaml.safe_load((ROLE / 'tasks' / name).read_text())

def flatten(items):
    for item in items:
        yield item
        for key in ('block', 'rescue', 'always'):
            yield from flatten(item.get(key, []))

class DeploymentTests(unittest.TestCase):
    def test_site_provisions_before_app_secret_and_workloads(self):
        names = [t.get('ansible.builtin.import_tasks') for t in flatten(tasks('main.yml'))]
        self.assertLess(names.index('credentials.yml'), names.index('postgres-provision.yml'))
        self.assertLess(names.index('postgres-provision.yml'), names.index('postgres-app-secret.yml'))
        self.assertLess(names.index('postgres-app-secret.yml'), names.index('application.yml'))

    def test_update_does_not_provision_or_scale_postgres(self):
        names = [t.get('ansible.builtin.import_tasks') for t in flatten(tasks('update.yml'))]
        for name in ('postgres.yml', 'postgres-start.yml', 'postgres-provision.yml'):
            self.assertNotIn(name, names)
        self.assertLess(names.index('postgres-live-storage.yml'), names.index('postgres-app-secret.yml'))
        self.assertLess(names.index('postgres-app-secret.yml'), names.index('application.yml'))

    def test_only_new_install_executes_initialization(self):
        ts = tasks('postgres-provision.yml')
        names = [t['name'] for t in ts]
        deny = names.index('Apply default deny before creating a PostgreSQL pod')
        for t in ts:
            if t.get('ansible.builtin.include_tasks') in ('postgres.yml', 'postgres-start.yml'):
                self.assertEqual(t['when'], 'distro_pg_new_install')
                self.assertLess(deny, names.index(t['name']))
        self.assertIn('Refuse ambiguous partial installation', names)
        self.assertIn('Refuse a fresh database if PostgreSQL PV already exists', names)
        self.assertIn('Refuse creation over legacy or orphan database objects', names)

    def test_existing_database_not_reapplied(self):
        text = (ROLE / 'tasks/postgres-live-storage.yml').read_text()
        for word in ("'apply'", "'delete'", "'scale'", "'patch'"):
            self.assertNotIn(word, text)
        self.assertIn('persistentVolumeReclaimPolicy', text)
        self.assertIn('claimRef.uid', text)
        self.assertIn('Retain', text)

    def test_application_secret_is_not_rotated(self):
        ts = tasks('postgres-app-secret.yml')
        names = [t['name'] for t in ts]
        self.assertLess(names.index('Refuse implicit PostgreSQL application credential rotation'), names.index('Create PostgreSQL application Secret'))
        self.assertLess(names.index('Verify supplied application password against running PostgreSQL before creating Secret'), names.index('Create PostgreSQL application Secret'))
        create = next(t for t in ts if t['name'] == 'Create PostgreSQL application Secret')
        self.assertIn("'create'", create['ansible.builtin.command']['argv'])
        self.assertTrue(create['no_log'])

    def test_schema_has_no_demo_data_or_destructive_ddl(self):
        text = (ROOT / 'k3s/postgres/schema.sql').read_text()
        self.assertEqual(text.count('CREATE TABLE'), 6)
        self.assertEqual(text.count('INSERT INTO'), 1)
        self.assertIn('INSERT INTO schema_version VALUES (1)', text)
        self.assertNotIn('DROP TABLE', text.upper())
        self.assertNotIn('TRUNCATE', text.upper())
        self.assertFalse((ROOT / 'pgdb.sql').exists())

    def test_default_deny_and_postgres_ingress(self):
        deny = yaml.safe_load((ROOT / 'k3s/base/networkpolicy-default-deny.yaml').read_text())['spec']
        self.assertEqual(deny['podSelector'], {})
        self.assertEqual(deny['ingress'], [])
        self.assertEqual(deny['egress'], [])
        self.assertEqual(set(deny['policyTypes']), {'Ingress', 'Egress'})
        policies = list(yaml.safe_load_all((ROOT / 'k3s/base/networkpolicy-allow.yaml').read_text()))
        pg = next(p['spec'] for p in policies if p['metadata']['name'] == 'allow-postgres-from-php')
        self.assertEqual(pg['podSelector'], {'matchLabels': {'app': 'postgres'}})
        self.assertEqual(pg['ingress'], [{'from': [{'podSelector': {'matchLabels': {'app': 'php'}}}], 'ports': [{'protocol': 'TCP', 'port': 5432}]}])

if __name__ == '__main__':
    unittest.main()
