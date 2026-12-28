# TLC para desenvolvimento paralelo no Codex

Esta versão do fork adapta as skills tlc-plan e tlc-implement do Tech Leads Club. O coordenador recebe um pedido normal e transforma o escopo em um plano único com critérios verificáveis. Tarefas menores, partes de um CRUD, módulos e testes independentes podem avançar ao mesmo tempo. Uma pergunta ou um pedido só de planejamento termina sem programação.

## Instalação no projeto

Use um repositório Git local com diretório .git, Python 3, Git e Codex CLI compatível com os modelos configurados. A instalação é local. O instalador preserva configurações existentes e recusa conflitos. Em um projeto com AGENTS.md, integre o bloco de route.md às instruções, mantendo as regras do projeto. Resolva antes qualquer conflito entre coordenadores.

**Atenção às permissões.** O instalador padrão escreve approval_policy = "never" e sandbox_mode = "danger-full-access" em .codex/config.toml quando o arquivo não existe. Isso permite que o coordenador execute comandos fora da pasta do projeto se o cliente permitir. Use apenas em projetos confiáveis. Para preservar o perfil do ambiente, inclua --keep-permissions. O instalador não altera o arquivo pessoal. As regras aplicadas pelo cliente podem prevalecer. Os autores da fila usam áreas de trabalho separadas dentro do projeto e sandbox workspace-write.

Na raiz do fork, execute

~~~sh
python3 -B tools/tlc-auto/install.py CAMINHO_DO_PROJETO
~~~

No pacote portátil, use python3 -B install.py CAMINHO_DO_PROJETO. No Windows, substitua python3 por py -3. Abra o projeto em uma sessão que carregue suas instruções. Confira a conta e a disponibilidade dos modelos. O host exige login ChatGPT, ignora chaves de API no ambiente dos autores e não compra créditos. O login sozinho não mede o saldo semanal.

## Comportamento

- Peça uma entrega indicando o resultado esperado. O agente planeja os arquivos, detalhes compartilhados, critérios, dificuldade e dependências reais em .specs/features/NOME. O compilador agrupa itens pequenos quando útil, protege a autoria exclusiva e ordena a fila. O usuário não precisa escolher agentes.
- O padrão em .tlc.json permite até 10 sessões de autoria simultâneas, 24 tentativas por funcionalidade e 420 segundos por tentativa. Uma tarefa independente usa uma vaga. Trabalho bloqueado não ocupa vaga. O limite é do coordenador local e não cobre outras máquinas, revisão ou processos externos.
- Para configurar um teto maior durante a instalação, use --slots 20 --max-sessions 24. A fila indica aumentos possíveis sem alterar os limites em execução. Um plano maior que o orçamento permanece bloqueado. Evite ajustar a política depois de congelar o plano.
- As rotas padrão usam GPT-6 Luna para tarefas mecânicas, GPT-6.1 Sol para desenvolvimento geral e GPT-6.3 Astra para risco crítico. Todas usam esforço médio. A fila valida a disponibilidade e registra o modelo solicitado. A precisão depende das provas e da revisão.
- Arquivos gerados que outro autor precisa ler exigem um verificador local de contrato. Cada entrega passa pelas verificações de escopo. O coordenador integra, executa os testes, resolve os problemas e solicita revisão independente. Nenhum desses passos exige uma aprovação interna do TLC.
- Uma falha de transporte reconhecida permite uma repetição com orçamento disponível. Uma entrega inválida ou falha de autenticação continua registrada. Não há promessa de conclusão caso a máquina durma, a cota termine ou o cliente seja interrompido. Mantenha o coordenador ativo.

## Acompanhamento

Na raiz do projeto instalado, o resumo pode ser consultado sem lançar agentes.

~~~sh
python3 -B .agents/skills/tlc-implement/scripts/status.py NOME
~~~

O resumo diferencia tarefas recebidas, integração e verificação. O código de saída é 0 para trabalho verificado, 1 para trabalho pendente e 2 para entrada inválida. O registro de eventos e os recibos ficam ao lado do plano. Logs brutos e cópias de recuperação ficam em .git/tlc-auto. Revise evidências antes de compartilhá-las.

A análise de trabalho está em tlc-plan/references/composition.md. O procedimento de execução, retomada, importação e verificação está em tlc-implement/references/automatic.md. O executável autobuild.py cuida da fila. O coordenador Codex acompanha a execução até a revisão. O fluxo local preserva exigências de autorização para ações externas ou destrutivas.

## Origem e licença

Adaptação das skills do [Tech Leads Club](https://github.com/tech-leads-club/agent-skills). O conteúdo das skills preserva a atribuição e a licença [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). O código segue a licença MIT do repositório. As mudanças deste fork incluem composição do trabalho, execução paralela local, roteamento de modelos e verificação de recibos.
