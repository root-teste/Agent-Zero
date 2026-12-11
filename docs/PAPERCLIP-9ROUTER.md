# Paperclip (Agente-Zero) + modelo local via 9router — proposta de desenho

Estado: **proposta**. Nada foi exposto nem ligado. Depende das decisões no fim.

## Objetivo
Duas inteligências a trabalhar na mesma frente:
- o **Agente Zero local** (modelo Qwen 9B no Ollama, memória e ferramentas da casa);
- uma **API paga** no Paperclip, para tarefas que precisem de outro modelo.

O Paperclip deve poder usar o modelo local como fornecedor, através de uma API compatível com OpenAI, sem acesso direto ao Ollama nem às ferramentas internas.

## Desenho proposto
1. **Gateway de modelo local**, no Agente Zero: uma rota `/v1/chat/completions` que só encaminha para o Ollama em loopback.
   - Autenticação por chave própria do gateway (diferente da chave da API principal).
   - Sem ferramentas, sem memória privada e sem o perfil Laboratório. Só texto entra e sai.
   - Limites de tokens, de pedidos por minuto e de tamanho do pedido.
2. **9router como fronteira**: o 9router (Servidor-2, `10.20.0.90:20128`) recebe o pedido do Paperclip e encaminha para o gateway local ou para a API paga, conforme a regra escolhida.
   - Regra explícita: nada privado segue para a API paga. Só pedidos marcados como públicos vão para fora.
3. **Paperclip** liga-se apenas ao 9router, nunca diretamente ao Agente Zero nem ao Ollama.

## Riscos a tratar antes de ligar
- O gateway local não pode expor o perfil Laboratório, nem ferramentas, nem o segundo cérebro.
- Chaves separadas por consumidor (Paperclip, 9router, NPM), com revogação.
- O 9router também é um ponto de exposição: confirmar que só escuta na LAN e que não encaminha para fallback desconhecido.
- O MCP na porta 8077 deve ser revisto antes: hoje expõe ferramentas de rede.

## Perguntas para decidir
1. O Paperclip deve usar só o modelo local, só a API paga, ou alternar conforme a tarefa?
2. Que API paga (nome do fornecedor e modelo)? Coloca a chave no `.env` ou no 9router, nunca no chat.
3. Podemos avançar com o gateway local em loopback, e o 9router como única ponte na LAN?
4. O MCP na 8077 é usado pelo Paperclip? Se sim, quais ferramentas precisa? (proposta: retirar `pentest_scan` e manter apenas leitura.)
