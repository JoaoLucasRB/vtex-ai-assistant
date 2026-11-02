import React, { useState } from "react";
import { Transport, operations } from "@catalog/graphql-client";
import { Button } from "../../atoms/Button";
export function Settings({ api }: { api: Transport }) {
  const [value, setValue] = useState(
    '{"category_id":"","version":"1","approved":false,"required":[],"specifications":{}}',
  );
  const [result, setResult] = useState("");
  return (
    <section className="cai-card">
      <h2>Perfis por categoria</h2>
      <Button
        onClick={async () => {
          const value = window.prompt(
            "Limite mensal de tokens (0 bloqueia novas chamadas)",
            "1000000",
          );
          if (value === null) return;
          try {
            await api.request(operations.settings, {
              settings: {
                monthly_tokens: Number(value),
                max_products: 100,
                retention_days: 90,
              },
            });
            setResult("Limites atualizados.");
          } catch (e) {
            setResult(String(e));
          }
        }}
      >
        Configurar orçamento
      </Button>
      <p>Aprovar um perfil exige revisar seus atributos obrigatórios.</p>
      <Button
        onClick={async () => {
          try {
            setResult(
              JSON.stringify(await api.request(operations.categories), null, 2),
            );
          } catch (e) {
            setResult(String(e));
          }
        }}
      >
        Descobrir categorias
      </Button>
      <Button
        onClick={async () => {
          try {
            setResult(
              JSON.stringify(await api.request(operations.config), null, 2),
            );
          } catch (e) {
            setResult(String(e));
          }
        }}
      >
        Consultar configurações
      </Button>
      <label>
        Perfil JSON
        <textarea
          rows={12}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
      </label>
      <Button
        onClick={async () => {
          try {
            await api.request(operations.profile, {
              profile: JSON.parse(value),
            });
            setResult("Perfil salvo.");
          } catch (e) {
            setResult(String(e));
          }
        }}
      >
        Salvar perfil
      </Button>
      <pre role="status">{result}</pre>
    </section>
  );
}
