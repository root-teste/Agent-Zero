# OSINT de pessoas, empresas e fotos

Toda pesquisa pertence a um **caso**, aberto com alvo, motivo e base (`proprio`, `autorizado`, `empresa`, `publico` ou
`antifraude`). Cada consulta fica no caso com a fonte e a data.

| ferramenta | o que faz | precisa de |
|---|---|---|
| `people.open` / `cases` / `report` / `delete` | abre, lista, relata e apaga casos | — |
| `people.username` | perfis públicos com um nome de usuário | Maigret |
| `people.instagram` | conta profissional pública do Instagram | `INSTAGRAM_USER_ID` e `INSTAGRAM_TOKEN` |
| `people.company` | empresa e sócios pelo CNPJ | — |
| `people.sanctions` | CEIS, CNEP, CEAF e pessoas politicamente expostas, pelo nome | `PORTAL_TRANSPARENCIA_KEY` |
| `people.links` | pares de perfis com sinais de serem da mesma pessoa | — |
| `people.reverse_image` | páginas onde a mesma imagem já apareceu | `GOOGLE_VISION_KEY` |
| `people.compare_faces` | compara duas fotos suas, no próprio PC | OpenCV e modelos |

As chaves podem ir no `.env` ou no cofre: `python -m core.lab.lab_keys set PORTAL_TRANSPARENCIA_KEY`.

## Instalação
**Maigret**, num ambiente separado para não misturar dependências:

```bash
python3 -m venv ~/.local/share/maigret && ~/.local/share/maigret/bin/pip install maigret==0.6.7
# no .env do agente
MAIGRET_BIN=/home/SEU-USUARIO/.local/share/maigret/bin/maigret
```

**Comparação de fotos**, no ambiente do agente:

```bash
pip install "opencv-python-headless>=5,<6"
mkdir -p ~/.local/share/agent-zero/face-models && cd ~/.local/share/agent-zero/face-models
base=https://github.com/opencv/opencv_zoo/raw/main/models
curl -LO $base/face_detection_yunet/face_detection_yunet_2023mar.onnx
curl -LO $base/face_recognition_sface/face_recognition_sface_2021dec.onnx
sha256sum -c <<'EOF'
8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4  face_detection_yunet_2023mar.onnx
0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79  face_recognition_sface_2021dec.onnx
EOF
```

Outra pasta: `FACE_MODELS_DIR` no `.env`.

## Como ler os resultados
- **Homônimos:** nome ou usuário igual não é a mesma pessoa. `people.links` marca "possível" com um sinal e "provável"
  com dois ou mais. Nenhum nível é prova, porque qualquer um pode copiar um nome ou um site.
- **Fotos:** a comparação responde "parecem", "não parecem" ou "inconclusivo". Exige um só rosto em cada foto e não
  guarda os dados dos rostos.
- **Busca reversa:** mostra cópias da imagem. Os nomes que o Google sugere são descartados.

## Limites de propósito
- Endereço, localização, telefone, e-mail e idade não são guardados, mesmo quando a fonte os oferece.
- Sites de namoro, conteúdo adulto, saúde e religião ficam fora da busca por usuário.
- Não há identificação por rosto, busca de rosto na web, senha vazada nem acesso com login.
- A foto da busca reversa vai para o Google. O agente pede confirmação a cada envio, exceto com `/liberar tudo`.
- `people.delete` apaga o caso e o relatório. O histórico do chat guarda o que foi mostrado na conversa.
