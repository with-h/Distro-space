
"""Cross-file deployment invariants, independent of any running cluster."""
from pathlib import Path
import re
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


def load_yaml(path):
    return yaml.safe_load(path.read_text())


def load_tasks(path):
    return yaml.safe_load(path.read_text())


class HardeningTests(unittest.TestCase):

    def test_nginx_route_probe_and_policy_ports_stay_consistent(self):
        config = (
            ROOT / 'config/nginx/nginx-site.conf'
        ).read_text()

        listen = int(re.search(r'listen ([0-9]+);', config).group(1))

        deployment = load_yaml(
            ROOT / 'k3s/base/nginx-deployment.yaml'
        )
        container = deployment['spec']['template']['spec']['containers'][0]

        service = load_yaml(
            ROOT / 'k3s/base/nginx-service.yaml'
        )

        policies = list(yaml.safe_load_all(
            (ROOT / 'k3s/base/networkpolicy-allow.yaml').read_text()
        ))

        policy = next(
            p for p in policies
            if p['metadata']['name'] == 'allow-nginx'
        )

        self.assertGreaterEqual(listen, 1024)
        self.assertEqual(service['spec']['ports'][0]['port'], 80)
        self.assertEqual(service['spec']['ports'][0]['targetPort'], listen)
        self.assertEqual(container['ports'][0]['containerPort'], listen)

        for probe in ['readinessProbe', 'livenessProbe']:
            self.assertEqual(
                container[probe]['httpGet']['port'],
                listen
            )

        for ingress in policy['spec']['ingress']:
            self.assertIn(
                listen,
                [p['port'] for p in ingress['ports']]
            )

    def test_database_volume_identity_and_write_paths(self):
        databases = [
            (
                'redis-statefulset.yaml',
                'redis',
                'redis-data',
                '/data'
            )
        ]

        for filename, statefulset, claim, mount in databases:
            with self.subTest(database=statefulset):
                doc = load_yaml(ROOT / 'k3s/base' / filename)

                self.assertEqual(doc['metadata']['name'], statefulset)

                self.assertEqual(
                    doc['spec']['volumeClaimTemplates'][0]
                    ['metadata']['name'],
                    claim
                )

                pod = doc['spec']['template']['spec']
                container = pod['containers'][0]

                self.assertIn(
                    {'name': claim, 'mountPath': mount},
                    container['volumeMounts']
                )

                self.assertTrue(
                    container['securityContext']['readOnlyRootFilesystem']
                )

                self.assertEqual(
                    pod['securityContext']['runAsUser'],
                    999
                )

                self.assertFalse(any(
                    c.get('securityContext', {}).get('runAsUser') == 0
                    for c in pod.get('initContainers', [])
                ))

                self.assertIn(
                    '/tmp',
                    [v['mountPath'] for v in container['volumeMounts']]
                )

    def test_postgres_cutover_order_and_mysql_retirement(self):
        tasks = load_tasks(
            ROOT / 'ansible/roles/distro/tasks/application.yml'
        )

        names = [task['name'] for task in tasks]

        # PostgreSQL must be verified before application deployment.
        required_before_apply = [
            'Require existing PostgreSQL StatefulSet',
            'Wait for PostgreSQL before deploying application',
            'Require PostgreSQL application credentials',
            'Verify PostgreSQL application authentication',
        ]

        apply_index = names.index('Apply application resources')

        for name in required_before_apply:
            with self.subTest(task=name):
                self.assertLess(names.index(name), apply_index)

        # PHP must be deployed and verified before MySQL is removed.
        php_driver = names.index('Verify PHP uses PostgreSQL')
        php_connection = names.index(
            'Verify PostgreSQL connectivity from PHP'
        )

        retention = names.index(
            'Set MySQL PVC retention policy before removing StatefulSet'
        )

        mysql_delete = names.index('Remove legacy MySQL StatefulSet')
        mysql_service_delete = names.index('Remove legacy MySQL Service')
        mysql_verify = names.index(
            'Confirm legacy MySQL removal and PVC preservation'
        )

        self.assertLess(apply_index, php_driver)
        self.assertLess(php_driver, php_connection)
        self.assertLess(php_connection, retention)
        self.assertLess(retention, mysql_delete)
        self.assertLess(mysql_delete, mysql_service_delete)
        self.assertLess(mysql_service_delete, mysql_verify)

        # The Redis backend must remain available.
        self.assertIn('Wait for Redis session store', names)

        # Daily retention is configured after application rollout.
        self.assertLess(
            names.index('Wait for web workloads'),
            names.index(
                'Configure daily chat retention after the web rollout'
            )
        )

   
    def test_mysql_is_excluded_from_postgres_application_overlay(self):
        tasks = load_tasks(
            ROOT / 'ansible/roles/distro/tasks/application.yml'
        )

        names = [task['name'] for task in tasks]

        self.assertIn(
            'Exclude legacy MySQL resources from application overlay',
            names
        )

        exclude_task = next(
            task for task in tasks
            if task['name'] ==
            'Exclude legacy MySQL resources from application overlay'
        )

        expression = str(
            exclude_task['ansible.builtin.set_fact']
        )

        self.assertIn('mysql-service.yaml', expression)
        self.assertIn('mysql-statefulset.yaml', expression)

        # Verify policies in the actual source Kustomization.
        base = load_yaml(
            ROOT / 'k3s/base/kustomization.yaml'
        )

        self.assertIn(
            'networkpolicy-allow.yaml',
            base['resources']
        )
        self.assertIn(
            'networkpolicy-default-deny.yaml',
            base['resources']
        )

        # Verify filtering only removes MySQL resources.
        excluded = {
            'mysql-service.yaml',
            'mysql-statefulset.yaml'
        }

        filtered = [
            resource for resource in base['resources']
            if resource not in excluded
        ]

        self.assertNotIn('mysql-service.yaml', filtered)
        self.assertNotIn('mysql-statefulset.yaml', filtered)
        self.assertIn('networkpolicy-allow.yaml', filtered)
        self.assertIn('networkpolicy-default-deny.yaml', filtered)
        self.assertIn('redis-service.yaml', filtered)
        self.assertIn('redis-statefulset.yaml', filtered)


    def test_mysql_retirement_preserves_pvc_and_is_idempotent(self):
        tasks = load_tasks(
            ROOT / 'ansible/roles/distro/tasks/application.yml'
        )

        by_name = {task['name']: task for task in tasks}

        # Check that PVC retention is configured before deletion.
        retention = by_name[
            'Set MySQL PVC retention policy before removing StatefulSet'
        ]

        retention_command = str(
            retention['ansible.builtin.command']['argv']
        )

        self.assertIn('whenDeleted', retention_command)
        self.assertIn('Retain', retention_command)
        self.assertIn('whenScaled', retention_command)

        # MySQL deletion must not delete its PVC.
        deletion = by_name['Remove legacy MySQL StatefulSet']

        deletion_command = str(
            deletion['ansible.builtin.command']['argv']
        )

        self.assertIn('statefulset/db', deletion_command)
        self.assertIn('--ignore-not-found', deletion_command)
        self.assertNotIn('pvc/db-data-db-0', deletion_command)

        # The Service can be deleted independently.
        service_deletion = by_name['Remove legacy MySQL Service']

        self.assertIn(
            'service/db',
            str(service_deletion['ansible.builtin.command']['argv'])
        )

        # PVC must be checked after StatefulSet deletion.
        pvc_check = by_name['Verify MySQL PVC is retained']

        self.assertIn(
            'db-data-db-0',
            str(pvc_check['ansible.builtin.command']['argv'])
        )

        # Repeated runs must tolerate an already absent StatefulSet.
        self.assertIn(
            '--ignore-not-found',
            deletion_command
        )

    def test_postgres_startup_probe_and_volume_retention(self):
        docs = list(yaml.safe_load_all((ROOT / 'k3s/postgres/postgres.yaml').read_text()))
        sts = next(doc for doc in docs if doc['kind'] == 'StatefulSet')
        self.assertEqual(sts['spec']['replicas'], 0)
        self.assertEqual(sts['spec']['persistentVolumeClaimRetentionPolicy'], {'whenDeleted': 'Retain', 'whenScaled': 'Retain'})
        self.assertEqual(sts['spec']['volumeClaimTemplates'][0]['metadata']['name'], 'postgres-data')
        self.assertIn('schema_version', sts['spec']['template']['spec']['containers'][0]['startupProbe']['exec']['command'][-1])

    def test_postgres_overlay_does_not_patch_missing_mysql_statefulset(self):
        template = (
            ROOT /
            'ansible/roles/distro/templates/kustomization.yaml.j2'
        ).read_text()

        self.assertNotRegex(
            template,
            r'kind:\s*StatefulSet\s*\n\s*name:\s*db'
        )


if __name__ == '__main__':
    unittest.main()
