# govOportunidadesScraping

Sistema de monitoramento inteligente de editais governamentais que avalia a relevância de documentos publicados em relação aos interesses de pesquisa de cada **Usuário** e envia notificações por e-mail.

## Language

**Usuário**:
Pessoa cadastrada com e-mail e senha para gerenciar seus **Interesses** de pesquisa e receber notificações de **Editais** relevantes, cujo acesso ao sistema depende do seu **Status do Usuário**.
_Avoid_: Assinante, cliente, conta

**Status do Usuário**:
Estado de acesso de um **Usuário** definido por um **Admin**: pendente (aguardando primeira decisão), aprovado (com acesso liberado) ou recusado (com acesso bloqueado).
_Avoid_: Situação, desativado, ativo, inativo

**Interesse**:
Tópico de pesquisa cadastrado por um **Usuário** (com status ativo ou pausado), composto por título curto, descrição em linguagem natural (critério semântico de relevância) e termos de triagem informados manualmente ou gerados automaticamente.
_Avoid_: Assunto de interesse, palavra-chave, tag, tema

**Admin**:
Administrador responsável por gerenciar o **Status do Usuário**, podendo aprovar ou recusar **Usuários** tanto no cadastro inicial quanto em atualizações posteriores.
_Avoid_: Moderador, superusuário

**Edital**:
Documento oficial publicado no portal do SIGEPE cujo conteúdo é extraído e submetido à **Avaliação de Relevância**.
_Avoid_: Oportunidade, documento, arquivo, PDF

**Avaliação de Relevância**:
Análise em duas etapas (triagem rápida e julgamento semântico) que determina se um **Edital** atende ao critério de um **Interesse**, registrando a decisão e a justificativa.
_Avoid_: Match, filtro, busca

**Notificação**:
E-mail enviado ao **Usuário** quando um **Edital** é aprovado na **Avaliação de Relevância** para ao menos um de seus **Interesses** ativos, com controle para evitar duplicidade.
_Avoid_: Alerta, disparo, mensagem
