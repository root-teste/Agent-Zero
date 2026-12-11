"""Núcleo do Agente Zero.

No Windows, todo programa externo (ssh, scp, nmap, docker, workers) é iniciado SEM janela de console.
Os processos de fundo (sentinela, MCP, Node Hub) rodam em pythonw, sem console próprio; sem isto o
Windows abria uma janela preta para cada ssh — várias de uma vez a cada ciclo de vigília do lab.
A saída continua capturada normalmente pelos pipes; só a janela deixa de existir.
"""
import os
import subprocess

if os.name == "nt" and not getattr(subprocess.Popen, "_az_quiet", False):
    _CREATE_NO_WINDOW = 0x08000000

    class _QuietPopen(subprocess.Popen):
        _az_quiet = True

        def __init__(self, *args, **kwargs):
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | _CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)

    subprocess.Popen = _QuietPopen
