#!/usr/bin/env python3
"""Exercise freshly built application images without production configuration/data."""
import argparse
import subprocess
import time
import uuid
from pathlib import Path
import yaml


def run(args, timeout=90):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError('Smoke command failed: ' + p.stdout[-1500:] + p.stderr[-1500:])
    return p.stdout


def test_resource_limits(kind):
    root = Path(__file__).resolve().parents[1]
    filename = {'redis':'redis-statefulset.yaml'}.get(kind, kind + '-deployment.yaml')
    resource = yaml.safe_load((root / 'k3s/base' / filename).read_text())
    limits = resource['spec']['template']['spec']['containers'][0].get('resources', {}).get('limits', {})
    memory = str(limits.get('memory', '512Mi')).replace('Gi','g').replace('Mi','m').replace('Ki','k')
    return ['--memory', memory, '--memory-swap', memory]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('kind', choices=['php', 'nginx', 'telegrambot', 'redis'])
    parser.add_argument('image')
    args = parser.parse_args()
    user = run(['docker', 'image', 'inspect', '--format', '{{.Config.User}}', args.image]).strip()
    expected = {'php': '82:82', 'nginx': '101:101', 'telegrambot': '65532:65532', 'redis': '999:1000'}[args.kind]
    if user != expected: raise RuntimeError('Unexpected runtime user: ' + user)
    common = ['docker', 'run', '--rm', '--read-only', '--cap-drop=ALL',
              '--security-opt=no-new-privileges', '--tmpfs', '/tmp:rw,nosuid,noexec'] + test_resource_limits(args.kind)
    if args.kind == 'php':
        run(common + ['--network', 'none', args.image, 'php-fpm', '-t'])
        network = 'distro-session-test-' + uuid.uuid4().hex[:12]
        redis = network + '-redis'
        worker = network + '-php'
        try:
            run(['docker', 'network', 'create', '--internal', network])
            run(['docker', 'run', '-d', '--name', redis, '--network', network, '--network-alias', 'redis',
                 '--read-only', '--cap-drop=ALL', '--user', '999:1000',
                 '--tmpfs', '/data:rw,uid=999,gid=1000'] + test_resource_limits('redis') + ['redis:8.10.4-alpine3.23',
                 'redis-server', '--save', '', '--appendonly', 'no', '--requirepass', 'fixture-session-smoke'])
            run(common[:2] + ['-d', '--name', worker] + common[3:] + ['--network', network, '-e', 'REDIS_PASSWORD=fixture-session-smoke', args.image])
            code = r'''if (extension_loaded("mysqli") || extension_loaded("pdo_mysql")) exit(1);
foreach (["pdo_pgsql", "mbstring", "redis"] as $extension) {
    if (!extension_loaded($extension)) throw new RuntimeException("Missing extension: " . $extension);
}
$upper = json_decode('"\u0422\u0415\u0421\u0422"');
$lower = json_decode('"\u0442\u0435\u0441\u0442"');
if (mb_strtolower($upper, "UTF-8") !== $lower) throw new RuntimeException("UTF-8 failed");
$r = new Redis();
$ready = false;
for ($i=0; $i<50; $i++) {
    try { if ($r->connect("redis",6379,1) && $r->auth(getenv("REDIS_PASSWORD"))) { $ready=true; break; } }
    catch (Throwable $e) {}
    usleep(100000);
}
if (!$ready) throw new RuntimeException("Test Redis unavailable");
require "/var/www/localhost/src/controlls/php/session.php";
startSession();
$_SESSION = ["user_id"=>1, "user_role"=>"user", "created_at"=>time(), "last_activity"=>time()];
$id = session_id();
persistSession();
session_id($id);
startSession();
if (($_SESSION["user_id"] ?? null) !== 1) throw new RuntimeException("Redis session roundtrip failed");
persistSession();
function record(int $type, string $content): string {
    return pack("CCnnCC", 1, $type, 1, strlen($content), 0, 0) . $content;
}
$socket = false;
for ($i=0; $i<50; $i++) {
    $socket = @stream_socket_client("tcp://127.0.0.1:9000", $errno, $error, 1);
    if ($socket) break;
    usleep(100000);
}
if (!$socket) throw new RuntimeException("FPM listener unavailable");
stream_set_timeout($socket, 10);
$params = ["GATEWAY_INTERFACE"=>"CGI/1.1", "SERVER_PROTOCOL"=>"HTTP/1.1", "REQUEST_METHOD"=>"GET",
    "SCRIPT_FILENAME"=>"/var/www/localhost/src/controlls/php/session_check.php",
    "SCRIPT_NAME"=>"/src/controlls/php/session_check.php", "REQUEST_URI"=>"/src/controlls/php/session_check.php",
    "SERVER_NAME"=>"smoke.invalid", "SERVER_PORT"=>"80", "REMOTE_ADDR"=>"127.0.0.1",
    "QUERY_STRING"=>"", "CONTENT_LENGTH"=>"0", "HTTP_COOKIE"=>session_name()."=".$id];
$encoded = "";
foreach ($params as $key=>$value) $encoded .= chr(strlen($key)).chr(strlen($value)).$key.$value;
fwrite($socket, record(1, pack("nCxxxxx", 1, 0)).record(4,$encoded).record(4,"").record(5,""));
function readBytes($socket, int $length): string {
    $data = "";
    while (strlen($data)<$length) {
        $chunk = fread($socket, $length-strlen($data));
        if ($chunk === false || $chunk === "") throw new RuntimeException("Truncated FPM response");
        $data .= $chunk;
    }
    return $data;
}
$response = "";
while (true) {
    $header = unpack("Cversion/Ctype/nid/nlength/Cpadding/Creserved", readBytes($socket,8));
    $content = $header["length"] ? readBytes($socket,$header["length"]) : "";
    if ($header["padding"]) readBytes($socket,$header["padding"]);
    if ($header["type"]===6) $response .= $content;
    if ($header["type"]===3) break;
}
fclose($socket);
$parts = explode("\r\n\r\n", $response, 2);
$session = json_decode($parts[1] ?? "", true);
if (($session["logged_in"] ?? false) !== true || ($session["user_id"] ?? null) !== 1) {
    throw new RuntimeException("FPM did not restore authenticated Redis session");
}
if (stripos($parts[0], "Cache-Control: no-store") === false) throw new RuntimeException("FPM session response cacheable");
session_id($id);
startSession();
destroyAppSession();
echo "PASS PHP extensions, UTF-8, Redis session and actual FPM session_check request\n";
'''
            try:
                print(run(['docker', 'exec', worker, 'php', '-r', code]).strip())
            except Exception:
                logs = subprocess.run(['docker', 'logs', worker], capture_output=True, text=True, timeout=10)
                print(logs.stdout[-1500:] + logs.stderr[-1500:])
                raise
        finally:
            subprocess.run(['docker', 'rm', '-f', worker], capture_output=True)
            subprocess.run(['docker', 'rm', '-f', redis], capture_output=True)
            subprocess.run(['docker', 'network', 'rm', network], capture_output=True)
    elif args.kind == 'nginx':
        name = 'distro-nginx-test-' + uuid.uuid4().hex[:12]
        try:
            run(['docker', 'run', '-d', '--name', name, '--network', 'none', '--add-host', 'php:127.0.0.1',
                 '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges', '--tmpfs', '/tmp:rw,nosuid,noexec'] + test_resource_limits('nginx') + [args.image])
            for i in range(20):
                p = subprocess.run(['docker', 'exec', name, 'wget', '-q', '-O', '/dev/null', 'http://127.0.0.1:8080/'], capture_output=True)
                if p.returncode == 0: break
                time.sleep(0.1)
            else: raise RuntimeError('Read-only non-root nginx did not serve the home page: ' + run(['docker','logs',name]))
            print('PASS non-root nginx HTTP startup with read-only root filesystem')
        finally:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True)
    elif args.kind == 'redis':
        name = 'distro-db-test-' + uuid.uuid4().hex[:12]
        volume = name + '-data'
        password = 'fixture-database-smoke'
        try:
            run(['docker', 'volume', 'create', volume])
            base = ['docker', 'run', '-d', '--name', name, '--network', 'none',
                    '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                    '--tmpfs', '/tmp:rw,nosuid,noexec'] + test_resource_limits(args.kind)
            run(base + ['--mount', 'type=volume,src=' + volume + ',dst=/data', args.image,
                'redis-server','--save','','--appendonly','yes','--appendfsync','always','--requirepass',password])
            check = ['docker','exec','-e','REDISCLI_AUTH=' + password,name,'redis-cli','--raw']
            def ready():
                return subprocess.run(check + ['PING'],capture_output=True,timeout=10).returncode == 0
            for i in range(90):
                if ready(): break
                time.sleep(1)
            else: raise RuntimeError(args.kind + ' non-root/read-only startup failed: ' + run(['docker','logs',name]))
            run(check + ['SET','session-smoke','persisted','EX','86400'])
            run(['docker','restart',name])
            for i in range(60):
                if ready(): break
                time.sleep(1)
            else: raise RuntimeError('Database restart failed')
            value = run(check + ['GET','session-smoke']).strip()
            if value != 'persisted':
                raise RuntimeError('Database did not preserve the synthetic record across restart')
            print('PASS ' + args.kind + ' non-root, read-only and persistence roundtrip')
        finally:
            subprocess.run(['docker','rm','-f',name],capture_output=True)
            subprocess.run(['docker','volume','rm',volume],capture_output=True)
    print('PASS runtime user ' + args.kind)

if __name__ == '__main__': main()
