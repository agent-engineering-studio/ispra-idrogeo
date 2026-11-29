# AI agents

IdroGEO's data answers questions people actually ask: *is my town in a
flood zone? How many landslides are there in this valley? Is anyone watching
the one above the road?* `ispra_idrogeo.facts` lets an AI agent answer them
from the source, with numbers it can cite, instead of from memory.

## Where AI helps, and your Anthropic key

--8<-- "README.md:ai"

## Answers with their source

--8<-- "README.md:facts"

## How an agent uses it

The library has no tool server: an assistant, or a tool server built on the
library, exposes each function of `ispra_idrogeo.facts` as one tool and
gives the model `ANSWER_RULES` as its instructions. A typical question takes
three or four calls. The agent turns a name into an ISTAT code, then reads
the figures for that code:

```mermaid
sequenceDiagram
    autonumber
    participant U as You
    participant A as AI agent
    participant F as ispra_idrogeo.facts
    participant I as IdroGEO API

    U->>A: "How many people live in high landslide hazard in Sarno?"
    A->>F: find_area(idrogeo, "Sarno")
    F->>I: list of municipalities (once, then kept)
    F-->>A: [{"code": …, "name": "Sarno", "level": "comuni"}]
    A->>F: area_risk(idrogeo, "comuni", code)
    F->>I: PIR indicators of that municipality
    F-->>A: residents per hazard class P1–P4, AA
    A->>F: monitoring_sites(idrogeo, municipality=code)
    F-->>A: sites, instruments, landslides watched
    A->>F: check_answer(draft, results, question)
    A-->>U: answer, figures, "Source: ISPRA — IdroGEO"
```

## Questions to try

- *Which province of Liguria has the largest share of residents in flood hazard P3?*
- *Which landslide monitoring sites are active in the province of Belluno, and with which instruments?*
- *Compare landslide hazard exposure (P3 + P4) of Sarno, Ischia and Casamicciola Terme.*
- *What do the movement codes 1, 2 and 6 mean, in Italian and in English?*
- *Download the Molise landslide points and tell me where the folder is.*

!!! warning "Answers are information, not a safety assessment"
    PAI hazard maps and the IFFI inventory are official, but an agent's
    summary of them is not. For decisions about a building, a site or an
    emergency, refer to the competent basin authority, region or civil
    protection service.

## For coding assistants: `llms.txt`

This site publishes [`llms.txt`](llms.txt), a short plain-text guide to the
library for AI coding assistants: what to call, in which order, and the traps
to avoid. Point your assistant at
`https://agentengineering.it/ispra-idrogeo/llms.txt`. The whole documentation
in one file is [`llms-full.txt`](https://agentengineering.it/ispra-idrogeo/llms-full.txt), and an agent skill for
coding assistants is [`SKILL.md`](https://agentengineering.it/ispra-idrogeo/SKILL.md) (also in `skills/ispra-idrogeo/`).
