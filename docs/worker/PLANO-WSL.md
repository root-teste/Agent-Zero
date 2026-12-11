# Worker de execução em WSL2 — plano (aguarda aprovação)

Data: 01/11/2026. Estado: **proposta**. Nada foi aplicado; a distribuição Ubuntu continua parada.

## Ficheiros propostos
- `wslconfig.proposto.txt` → `%USERPROFILE%\.wslconfig`: limita memória (8 GB), CPUs (4), NAT e firewall.
- `wsl.conf.proposto.txt` → `/etc/wsl.conf` dentro do Ubuntu: sem montagem de C:, sem interop com o Windows.

## Passos após aprovação (cada um reversível)
1. Fazer cópia do estado atual: `wsl --export Ubuntu %USERPROFILE%\backups-wsl\ubuntu-antes.tar`.
2. Copiar `wslconfig.proposto.txt` para `%USERPROFILE%\.wslconfig`.
3. Dentro do Ubuntu: gravar `wsl.conf.proposto.txt` em `/etc/wsl.conf` (com `sudo`).
4. No Windows: `wsl --shutdown`; arrancar o Ubuntu.
5. Verificações:
   - `free -h` → total ≈ 8 GB.
   - `nproc` → 4.
   - `ls /mnt` → sem `c`.
   - `cmd.exe` → deve falhar (interop desligado).
   - `curl -m 5 https://example.com` → define o comportamento de rede que queremos.
6. Criar um utilizador sem `sudo` para o worker; o worker nunca corre como root.

## Limites conhecidos
- NAT + firewall do Hyper-V não limitam destinos de saída por si só. Para isso, `ufw` dentro da VM com lista explícita de destinos.
- O WSL2 corre um kernel Linux próprio numa VM leve (Hyper-V), mas partilha o hardware e a rede do host. Para código não revisto, a fronteira forte continua a ser a VM no Proxmox (passo posterior).
- As definições do `.wslconfig` são globais a todas as distribuições WSL2; aplicá-las afeta qualquer outra distribuição instalada.
- Não há GPU no worker; a RTX 3060 fica para a inferência no Windows.

## Reversão
- `wsl --import` a partir do `.tar` da cópia, ou apagar `%USERPROFILE%\.wslconfig` e repor `/etc/wsl.conf`.
