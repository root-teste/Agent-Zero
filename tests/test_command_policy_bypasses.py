import pytest

from core.guard import command_policy as policy


@pytest.mark.parametrize("argv,expected", [
    (["ip", "link", "show"], policy.READ),
    (["ip", "addr", "show"], policy.READ),
    (["ip", "link", "set", "eth0", "up"], policy.CHANGE),
    (["ip", "route", "add", "10.0.0.0/8", "dev", "eth0"], policy.CHANGE),
    (["ip", "route", "del", "default"], policy.DESTRUCTIVE),
    (["ip", "neigh", "flush", "dev", "eth0"], policy.DESTRUCTIVE),
    (["awk", "BEGIN{system(\"id\")}"], policy.CHANGE),
    (["sort", "arquivo.txt"], policy.READ),
    (["sort", "-o", "/tmp/saida", "arquivo.txt"], policy.CHANGE),
    (["sort", "--output=/tmp/saida", "arquivo.txt"], policy.CHANGE),
    (["sort", "--compress-program=sh", "arquivo.txt"], policy.CHANGE),
    (["journalctl", "-u", "nginx"], policy.READ),
    (["journalctl", "--vacuum-time=1s"], policy.DESTRUCTIVE),
    (["journalctl", "--rotate"], policy.CHANGE),
    (["git", "branch", "-a"], policy.READ),
    (["git", "branch", "-D", "main"], policy.DESTRUCTIVE),
    (["git", "remote", "-v"], policy.READ),
    (["git", "remote", "add", "origin", "https://exemplo.invalid/repo.git"], policy.CHANGE),
    (["find", "/", "-delete"], policy.DESTRUCTIVE),
    (["find", "/tmp", "-fprint", "/tmp/out"], policy.CHANGE),
    (["env", "rm", "-rf", "/"], policy.DESTRUCTIVE),
])
def test_command_policy_bypass_regressions(argv, expected):
    assert policy.classify(argv) == expected
