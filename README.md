<div align="center">

# ONEXT OS

**Uma nova energia para o Galaxy S10**

![Exynos 9820](https://img.shields.io/badge/Exynos-9820-1f6feb)
![Instalação](https://img.shields.io/badge/instala%C3%A7%C3%A3o-TWRP-6e40c9)
![Status](https://img.shields.io/badge/status-iniciando%20no%20S10%2B-2ea043)

</div>

Antes chamada de **X-Nova OS**.

> [!CAUTION]
> ROM experimental. No S10+ (SM-G975F) ela **já inicia** (Build 18, One UI 9 / Android 17). Os recursos do aparelho ainda estão em teste. Instale por sua conta e risco.

## Aparelhos

| Modelo | Codinome | Situação |
| :--- | :--- | :--- |
| Galaxy S10 (SM-G973F) | `beyond1lte` | Em desenvolvimento |
| Galaxy S10+ (SM-G975F) | `beyond2lte` | Inicia (Build 18). Recursos em teste. Exige partições maiores |

Outros modelos, como S10e, SM-G975N e versões Snapdragon, não são suportados.

## Antes de instalar

- [ ] Fazer backup fora do celular, **incluindo o EFS**
- [ ] Ter o firmware original e o PIT do aparelho para restaurar
- [ ] Formatar o `/data` em **F2FS** (apaga todos os dados)
- [ ] No S10+, aumentar as partições antes: o instalador não faz isso
- [ ] Guardar o ZIP fora do armazenamento interno

> [!WARNING]
> A ROM **desativa a criptografia** do `/data`: quem tiver acesso ao aparelho pode ler seus arquivos.

## Para desenvolvedores

[Etapas do build](docs/BUILD-STAGES.md) · [Integração](docs/INTEGRATION.md) · [Pipeline](docs/ALPHA.md) · [Nome do projeto](docs/X-NOVA-OS.md)

```bash
python3 -m unittest discover -s tests -v
python3 scripts/verify_reference.py
python3 scripts/verify_audit.py
```

---

<div align="center">

[Créditos e licenças](CREDITOS.md)

</div>
