# Quadro de Horários UFF

## Como executar

Execute o backend e o Vite em terminais separados:

```bash
python -m uvicorn backend.src.main:app --host 127.0.0.1 --port 8000 --reload
npm --prefix frontend run dev
```

## Catálogo local

Ao abrir o site, o backend inicia em segundo plano a pré-carga do catálogo do semestre padrão caso ainda não exista no SQLite. O catálogo contém apenas turmas de Ciência da Computação (curso UFF `31`), é público e compartilhado entre usuários; não usa CPF, senha nem cookies pessoais. Os dados não são apagados por idade: uma visita inicia atualização em segundo plano quando a última coleta bem-sucedida tem mais de 7 dias. Enquanto atualiza, o site preserva a última cópia e continua usando-a; ela só é substituída quando a nova coleta termina com sucesso. Buscas por matéria, código e professor e a paginação são locais. A coleta tem limite de 50 páginas e intervalo de 1 segundo entre requisições; após falha, aguarda 6 horas antes de tentar novamente.

A coleta cobre somente Ciência da Computação no semestre selecionado. O catálogo geral anteriormente indicou 473 páginas; o filtro por curso reduz o escopo e a aplicação interrompe a coleta se ainda exceder o limite configurado. A primeira busca pode levar algum tempo; o progresso é exibido na tela.

## Filtros padrão

O app abre inicialmente com:

- semestre: `20262`;
- curso: `31`, Ciência da Computação;
- currículo: `1592`, identificador `31.02.002`;
- localidade: `1`, Niterói;
- modalidade: `1`, Presencial;
- curso de férias: `false`.
