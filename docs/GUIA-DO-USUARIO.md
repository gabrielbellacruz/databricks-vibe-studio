# Guia do usuário

Para quem cria e aprova apps: pessoas de negócio, analistas, gestores. Você não precisa saber programar.
Você descreve o app numa conversa, vê o resultado na hora e o Vibe Studio cuida de revisão, teste e
publicação com a equipe de tecnologia.

## As 5 etapas

No topo de cada projeto há uma linha com as 5 etapas. A etapa atual fica destacada. Logo abaixo, o
painel **"Agora"** diz **o que fazer agora** e de quem é a vez, e o painel **"Próximos passos"** mostra o que
vem depois.

| Etapa | O que acontece | Quem age |
|---|---|---|
| **1. Começar** | Criamos o espaço do seu app e o repositório com o modelo padrão da empresa (cerca de 1 minuto) | Sistema |
| **2. Construir** | Você conversa com o assistente, escolhe os dados e vê o app funcionando na prévia | **Você** |
| **3. Revisão técnica** | A equipe de tecnologia revisa a sua versão antes de ir para teste | Tecnologia |
| **4. Validação do negócio** | A versão roda no ambiente de teste para o negócio validar e aprovar | Quem aprova pelo negócio |
| **5. No ar** | A versão aprovada é publicada no ambiente oficial, para todos usarem | Sistema |

O selo **"É a sua vez"** aparece quando a próxima ação é sua. Quando a vez é de outra pessoa, o painel
mostra quem está com a versão, e você pode continuar trabalhando ou só acompanhar.

![Projeto na etapa 4, aguardando a validação do negócio](img/validacao-do-negocio.png)

## Papéis

Os papéis são dados por área. O administrador da área atribui os papéis em **Área → "Pessoas da área"**.

| Papel (como aparece na tela) | Pode |
|---|---|
| **Cria apps** | Criar projetos, conversar com o assistente, escolher dados, enviar para revisão |
| **Revisa (tecnologia)** | Acompanhar e ver detalhes técnicos. A revisão em si é feita no GitHub |
| **Aprova (negócio)** | Aprovar a versão no ambiente de teste ou pedir ajustes |
| **Administra** | Tudo acima, além de gerenciar a área e as pessoas |

Por segurança, **quem enviou uma versão não pode aprová-la**. Peça a outra pessoa com o papel de aprovação.

## Etapa 1: criar o projeto

1. Na tela inicial, entre na sua **área** (ex.: Comercial) e clique em **"Novo projeto"**.
2. Preencha:
   - **Nome do app**, por exemplo "Análise de Clientes".
   - **Qual é a ideia?** Descreva com suas palavras, por exemplo: "Quero ver os clientes por segmento, o
     ticket médio e quem está há mais de 90 dias sem comprar". Isso vira a primeira mensagem para o
     assistente.
   - **Modelo e preferências:** o modelo padrão da empresa já vem escolhido. Em **Visual**, escolha o
     estilo. Em **Guardar informações digitadas no app**, diga se o app só mostra dados ou se as pessoas
     vão digitar informações nele.
   - **Opções avançadas** (opcional): o **identificador do projeto**, que vira o nome do app e do repositório,
     e a **visibilidade do repositório**. Na dúvida, deixe como está.
3. Clique em **"Criar projeto"**. Aparece **"Preparando seu projeto"** e, em cerca de 1 minuto, a etapa 2
   começa.

Pode aparecer o aviso **"Aguardando a equipe de tecnologia liberar a publicação deste projeto"**. Isso
não impede nada agora: você pode construir à vontade. A liberação só é necessária quando a versão for para
o ambiente de teste, e a tecnologia cuida disso.

## Etapa 2: construir

O **Espaço de construção** tem a conversa à esquerda e três abas à direita.

### Conversar com o assistente

- Escreva o que o app deve fazer ou mudar e tecle **Enter**. **Shift+Enter** quebra a linha.
- Exemplos: "Crie uma página com os principais números do mês", "Adicione um gráfico de barras por região",
  "Coloque um filtro de data no topo", "Mostre uma tabela com os 10 maiores clientes".
- Enquanto o assistente trabalha, você vê os passos e os arquivos alterados. Para interromper, clique em
  **Parar**.
- Cada resposta cria uma nova **versão** do app ("Versão N · ver mudanças").
- Peça uma coisa de cada vez. É mais rápido e mais fácil de conferir.
- **Nunca cole senhas, tokens ou dados sensíveis na conversa.** A plataforma mascara padrões conhecidos,
  mas o cuidado é seu.

### Aba Prévia

- A cada nova versão, o app é atualizado na prévia. Leva de 1 a 3 minutos ("Preparando seu app…").
  Enquanto isso, a versão anterior continua visível.
- Se a prévia não aparecer dentro da página, clique em **"Abrir em nova aba"**. Alguns navegadores bloqueiam
  apps dentro de outra página.
- A prévia é **só sua e do time do projeto**. Ela é pausada depois de um tempo sem uso. Para ligá-la de novo,
  clique em **"Atualizar prévia"**.

### Aba Dados

1. Navegue por **catálogo → schema → tabela**. Você só vê os dados a que já tem acesso no Databricks.
2. Abra uma tabela para ver as colunas e uma amostra.
3. Marque as tabelas que o app vai usar (até 20) e clique em **"Salvar dados do app"**. Isso cria uma nova
   versão e atualiza a prévia.

Quem abrir o app também só verá os dados a que tem acesso. Se aparecer **"Sem acesso a estes dados"**,
peça acesso ao responsável pelos dados.

### Aba Arquivos

Mostra os arquivos do app, só para consulta. Arquivos com cadeado ("Controlado pela tecnologia") só a
tecnologia altera. No **histórico de versões** você vê o que mudou em cada versão e pode
**"Voltar para esta versão"**, sem perder as outras.

### Quando estiver bom: enviar para revisão

Clique em **"Enviar para revisão"** e escreva um resumo do que o app faz ou do que mudou. Aparece
**"Enviando para revisão"** e depois **"Em revisão pela tecnologia"**.

## Etapa 3: revisão técnica

A equipe de tecnologia confere a versão. Você será avisado quando a revisão terminar e pode continuar
ajustando enquanto isso. Se mandar de novo, o pedido de revisão é atualizado.

- **"A tecnologia pediu ajustes"**: o comentário aparece no painel ("O que a tecnologia pediu") e na
  conversa. Peça os ajustes ao assistente e clique em **"Enviar para revisão"** de novo.
- Aprovada, a versão segue sozinha para o ambiente de teste ("Colocando no ambiente de teste", alguns
  minutos).

## Etapa 4: validação do negócio

1. Em **"Onde ver o app"**, abra o **Ambiente de teste** e confira se está tudo certo.
2. Quem tem o papel de aprovação escolhe:
   - **"Aprovar e publicar"**: a versão vai para o ambiente oficial.
   - **"Pedir ajustes"**: o comentário é obrigatório e vira uma mensagem na conversa. O projeto volta para
     **Construir**, e nada do que foi feito se perde.

O botão de aprovar fica desabilitado para quem enviou a versão. O motivo aparece logo abaixo do botão. Em
casos excepcionais, um **administrador da área** pode **"Aprovar como exceção (admin)"**, com uma
justificativa obrigatória. A exceção fica registrada.

Se aparecer **"Falha ao instalar no ambiente de teste"**, veja o motivo no painel:
- se for um problema no app, peça a correção ao assistente e envie de novo;
- se depender da tecnologia (por exemplo, "A TI ainda não liberou a credencial de publicação deste app"),
  aguarde e use **"Tentar instalar no teste de novo"**.

## Etapa 5: no ar

**"Seu app está no ar"**: a versão aprovada está no **Ambiente oficial** ("Onde ver o app" → Ambiente oficial).
Para dar acesso a outras pessoas, peça à tecnologia.

Para evoluir o app, é só conversar com o assistente de novo. Começa uma nova versão (etapa 2), e a versão
atual continua no ar ("Versão N continua no ar") até a nova ser aprovada.

Se aparecer **"Falha na publicação oficial"**, a versão anterior continua no ar. Use
**"Tentar publicar de novo"** ou acione a tecnologia.

## Onde ver o app

| Ambiente | Para quê | Quem vê |
|---|---|---|
| **Prévia** | Ver cada mudança enquanto constrói | Você e o time do projeto |
| **Ambiente de teste** | O negócio validar a versão | Quem a área definir |
| **Ambiente oficial** | Uso no dia a dia | Todos com acesso |

"Ainda não publicado" quer dizer que a versão ainda não chegou àquele ambiente.

## Dicas e dúvidas comuns

- **"O assistente ainda está trabalhando"**: espere a resposta terminar ou clique em **Parar**.
- **"Assistente indisponível no momento"**: a conversa fica pausada, mas prévia, arquivos, dados e envio
  continuam funcionando. Avise a tecnologia.
- **"Atualizar status"** pede à plataforma que confira agora o andamento no GitHub e no Databricks. Ela
  também confere sozinha a cada poucos segundos.
- **"A operação foi interrompida (a plataforma reiniciou)"**: clique de novo na ação. Nada se perde.
- A **linha do tempo** do projeto mostra tudo o que aconteceu e quem fez.
- Outros problemas: [TROUBLESHOOTING.md](TROUBLESHOOTING.md#para-quem-usa-a-plataforma).
