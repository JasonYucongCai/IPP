# Formal Definition of the Information Processing Protocol — Version 0.2.3

**Document Status:** Specification  
**Version:** 0.2.3  
**Date:** 2026-08-05  
**Replaces:** IPP v0.2.2 (§6.1–6.7)  
**Schema URI:** `https://ipp-spec.org/v0.2.3/schema.json`

---

## §7.1 Architectural Model

### 7.1.1 Constituent Separation

IPP v0.2.3 partitions the protocol into two orthogonal constituents, $\mathfrak{C} = \{\mathcal{F}, \mathcal{I}\}$, where:

| Constituent | Formal Nature | Cardinality | Denotation |
|:---|:---|:---|:---|
| $\mathcal{F}$ — **IPP Json File** | Static, declarative specification | $|\mathcal{F}| = 1$ per node | The formal definition of a single information-processing locus |
| $\mathcal{I}$ — **IPP Interface** | Dynamic, procedural realization | $|\mathcal{I}| = 3$ runtime peers | The runtime instantiation: $\mathcal{I} = \{\Gamma, \Omega, \Xi\}$ |

**Definition 1 (Runtime Peer Triple).** The IPP Interface $\mathcal{I}$ consists of exactly three autonomous runtime entities:
- $\Gamma$ — the **IPP Constructor** (Independent Agent)
- $\Omega$ — the **IPP Object** (Node)
- $\Xi$ — the **IPP Executor** (Edge Connector / Runtime Enforcer)

### 7.1.2 Structural Refinement from v0.2.2

Let $\mathcal{I}_{2.2} = \{\Gamma_{2.2}, \Xi_{2.2}\}$ denote the v0.2.2 interface (Constructor, Executor) and $\mathcal{I}_{2.3} = \{\Gamma, \Omega, \Xi\}$ denote the v0.2.3 interface. The refinement mapping $\rho: \mathcal{I}_{2.2} \to \mathcal{I}_{2.3}$ is defined by:

$$\rho(\Gamma_{2.2}) = \Gamma \quad \text{(elevation: function $\to$ agent)}$$
$$\rho(\Xi_{2.2}) = \{\Omega, \Xi\} \quad \text{(decomposition: monolith $\to$ two independent peers)}$$

The inverse image $\rho^{-1}(\{\Omega, \Xi\})$ recovers the v0.2.2 Executor by composition.

### 7.1.3 Core Design Invariant

> **Invariant 0 (Constructor Independence).** $\Gamma$ is not structurally coupled to $\mathcal{F}$. The morphism $\Gamma: \mathcal{F} \to \Omega \times \Xi$ is an *external* mapping — $\Gamma$ itself is not defined by, nor contained within, any IPP Json File. $\Gamma$ may be realized as any autonomous agent $\mathcal{A}$ (including a large language model, a code-generation system, a human operator, or a pure function) satisfying the construction protocol specified in §7.8.

After the construction event, $\Gamma$ becomes *redundant* with respect to runtime operation (it is not on the critical execution path). However, $\Gamma$ remains *recallable*: $\forall t > t_{\text{construct}}, \; \Omega \rightsquigarrow \Gamma \lor \Xi \rightsquigarrow \Gamma$, where $\rightsquigarrow$ denotes the recall relation defined in §7.8.3.

### 7.1.4 Architectural Diagram

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                           IPP v0.2.3 — Formal Architecture                    │
│                                                                               │
│  ┌──────────────────────────────────┐   ┌──────────────────────────────────┐ │
│  │    F — IPP Json File             │   │    I — IPP Interface              │ │
│  │    (declarative specification)    │   │    (procedural realization)       │ │
│  │                                  │   │                                   │ │
│  │  ω_decl : IPP Object Declaration │   │  ┌────────────────────────────┐  │ │
│  │    · input  : Port              │───►│  │  G — IPP Constructor       │  │ │
│  │    · process: ProcessSpec       │   │  │  (Independent Agent)        │  │ │
│  │    · output : Port              │   │  │                            │  │ │
│  │                                  │   │  │  G : F → O × X            │  │ │
│  │  ξ_decl : IPP Executor Decl.    │   │  │  G ∈ {AI, code-gen, human, │  │ │
│  │    · integrity   : IntegritySpec│───►│  │       λ-calculus}         │  │ │
│  │    · policy      : PolicySpec   │   │  └────────┬─────────┬─────────┘  │ │
│  │    · provenance  : ProvSpec     │   │           │         │             │ │
│  │    · error       : ErrorSpec    │   │    construct_O  construct_X      │ │
│  │    · edge_topology: TopoSpec    │   │           │         │             │ │
│  └──────────────────────────────────┘   │           ▼         ▼             │ │
│                                         │  ┌─────────────┐ ┌────────────┐ │ │
│                                         │  │ O — IPP     │ │ X — IPP    │ │ │
│                                         │  │    Object   │ │    Executor│ │ │
│                                         │  │   (Node)    │ │   (Edge    │ │ │
│                                         │  │             │ │   Connector│ │ │
│                                         │  │ · handler   │ │   / Enf.)  │ │ │
│                                         │  │ · ports     │ │            │ │ │
│                                         │  │ · state     │ │ · guards   │ │ │
│                                         │  └──────┬──────┘ │ · topology │ │ │
│                                         │         │        └─────┬──────┘ │ │
│                                         │         │   peers       │        │ │
│                                         │         └─── O ⊥ X ───┘        │ │
│                                         │    (O and X are independent)     │ │
│                                         └──────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────┘
```

where $\bot$ denotes structural independence (Definition 3).

---

## §7.2 The IPP Json File — Formal Syntax and Semantics

### 7.2.1 Abstract Syntax

Let $\Sigma_{\text{IPP}}$ denote the formal alphabet of IPP v0.2.3. A well-formed IPP Json File $\mathcal{F}$ is a term satisfying the grammar:

```
F ::= { "$schema": S, "ipp_version": V, "node_id": N, ω_decl, ξ_decl }
S ::= "https://ipp-spec.org/v0.2.3/schema.json"
V ::= "0.2.3"
N ::= <string>     — globally unique node identifier within the IPP topology

ω_decl ::= { "input": Port, "process": ProcessSpec, "output": Port }
ξ_decl ::= { "integrity": IntegritySpec, "policy": PolicySpec,
             "provenance": ProvenanceSpec, "error_handling": ErrorSpec,
             "edge_topology": TopologySpec }
```

The grammar defines exactly two top-level declaration blocks: $\omega_{\text{decl}}$ (the IPP Object Declaration) and $\xi_{\text{decl}}$ (the IPP Executor Declaration). The former `constructor_declaration` from v0.2.2 is **retired** — $\xi$ is declared directly as a first-class specification.

### 7.2.2 Structural Comparison with v0.2.2

| v0.2.2 Term | v0.2.3 Term | Formal Justification |
|:---|:---|:---|
| `constructor_declaration` | `ipp_executor` ($\xi_{\text{decl}}$) | $\Xi$ is elevated from an artifact of $\Gamma$ to a first-class specification — $\Gamma$ reads $\xi_{\text{decl}}$ as an independent agent, not as its own operational contract |
| $\Gamma_{2.2}: \mathcal{F}_{2.2} \to \Xi_{2.2}$ (pure) | $\Gamma: \mathcal{F} \to \Omega \times \Xi$ (agent) | The arrow is no longer a function in **Set**; it is a morphism in the category of autonomous agents |
| $\omega_{\text{decl}}$ static only | $\Omega$ as a constructed runtime entity | $\Omega$ acquires operational semantics — it is a member of the runtime triple, not merely a syntactic block |

### 7.2.3 The Port — Formal Definition (Preserved from v0.2.2)

**Definition 2 (Port).** A *Port* $\Pi$ is a structural contract at an information boundary, defined as the Cartesian product of three orthogonal sub-structures:

$$\Pi := \Phi \times A \times T$$

where:
- $\Phi$ — the **core flow** (data plane): $\Phi = \Lambda_1 \times \Lambda_2 \times \Lambda_3$, comprising Payload ($\Lambda_1$), Metadata ($\Lambda_2$), and Control/Status ($\Lambda_3$)
- $A$ — the **accommodation** (operational metadata plane): $A = \Lambda_4 \times \Lambda_7$, comprising Routing/Addressing ($\Lambda_4$) and Policies/QoS ($\Lambda_7$)
- $T$ — the **template** (structural contract): $T = \Lambda_6$, the Schema/Template layer

The orthogonality property $\Pi \cong \Phi \times A \times T$ guarantees that each factor can evolve independently without requiring modification of the others (Invariant I7).

**Layer-to-Port Mapping:**

| Port Factor | Layers Contained | Semantic Domain |
|:---|:---|:---|
| $\Phi$ (core_flow) | $\Lambda_1, \Lambda_2, \Lambda_3$ | Data plane: content, format, pipeline state |
| $A$ (accommodation) | $\Lambda_4, \Lambda_7$ | Operational metadata: identity, routing, constraints |
| $T$ (template) | $\Lambda_6$ | Structural contract: schema, validation rules |

---

## §7.3 The IPP Interface — Formal Semantics

### 7.3.1 Operational Domain

The IPP Interface $\mathcal{I} = \{\Gamma, \Omega, \Xi\}$ is the procedural complement to $\mathcal{F}$. Each member of $\mathcal{I}$ is a runtime entity with its own lifecycle, state space, and operational semantics.

**Definition 3 (Structural Independence).** Two runtime entities $E_1, E_2 \in \mathcal{I}$ are *structurally independent*, denoted $E_1 \bot E_2$, iff:
1. $\text{Lifecycle}(E_1) \cap \text{Lifecycle}(E_2) = \varnothing$ — no shared lifecycle transitions
2. $\text{State}(E_1) \cap \text{State}(E_2) = \varnothing$ — disjoint state spaces
3. $\nexists \; f: \text{State}(E_1) \to \text{State}(E_2)$ that is necessarily invoked during normal operation

From Definition 3 we obtain the central theorem of v0.2.3:

**Theorem 1 (Object-Executor Independence).** $\Omega \bot \Xi$.

*Proof.* $\Omega$ manages the core process (handler, ports, node-local state); $\Xi$ manages enforcement (guardrails, topology, audit). Their state spaces are disjoint by construction: $\text{State}(\Omega) = \{\text{handler}, \text{ports}, \sigma_{\text{node}}\}$ and $\text{State}(\Xi) = \{\text{circuit\_breaker}, \text{rate\_limiter}, \text{audit\_cursor}, \text{topology\_state}\}$. Neither's lifecycle requires the other's state. $\square$

### 7.3.2 Entity Definitions

**Definition 4 (IPP Constructor — $\Gamma$).** $\Gamma$ is the *independent agent* responsible for the initial construction and subsequent re-construction of $\Omega$ and $\Xi$. $\Gamma$ reads $\mathcal{F}$ and produces the pair $(\Omega, \Xi)$. $\Gamma$ is not a pure function — its implementation may incorporate reasoning, code generation, human judgment, or any autonomous decision procedure. Formally:

$$\Gamma \in \mathcal{A} \quad \text{s.t.} \quad \Gamma \Vdash \mathcal{F} \leadsto (\Omega, \Xi)$$

where $\mathcal{A}$ is the class of autonomous agents and $\Vdash \cdot \leadsto \cdot$ denotes the construction relation defined in §7.8.

**Definition 5 (IPP Object — $\Omega$).** $\Omega$ is the *node* — the constructed runtime entity that executes the core information-processing transformation. It is characterized by the tuple:

$$\Omega := (\Pi_{\text{in}}, \mathcal{H}, \Pi_{\text{out}}, \sigma_{\Omega}, \gamma_{\Omega})$$

where:
- $\Pi_{\text{in}}, \Pi_{\text{out}}$ — Input and Output Ports (Definition 2)
- $\mathcal{H}: \text{Payload} \times \text{Context} \to \text{Payload}$ — the core process handler
- $\sigma_{\Omega}$ — internal node state (mutable across invocations)
- $\gamma_{\Omega}$ — a back-reference to $\Gamma$ for recall (Definition 9)

**Definition 6 (IPP Executor — $\Xi$).** $\Xi$ is the *edge connector / runtime enforcer*. It is characterized by the tuple:

$$\Xi := (\iota, \pi, \rho, \varepsilon, \tau, \gamma_{\Xi})$$

where:
- $\iota$ — Integrity guard (checksum/signature verification and attachment)
- $\pi$ — Policy guard (rate limiting, cost caps, latency SLAs, security clearance)
- $\rho$ — Provenance recorder (hash-chained append-only audit log)
- $\varepsilon$ — Error handler (circuit breaker, retry/backoff, fallback chain, escalation)
- $\tau$ — Edge topology manager (upstream/downstream routing, backpressure, acknowledgments)
- $\gamma_{\Xi}$ — a back-reference to $\Gamma$ for recall (Definition 9)

### 7.3.3 The Three-Entity Construction Diagram

```
                        F (IPP Json File)
                        │
          ┌─────────────┼─────────────┐
          │ ω_decl                    │ ξ_decl
          ▼                           ▼
┌─────────────────────────────────────────────────┐
│              G (IPP Constructor)                 │
│                                                  │
│  G ∈ A  (autonomous agent class)                 │
│  G ⊧ F ↝ (O, X)                                 │
│                                                  │
│  Construction protocol:                          │
│    1. parse(ω_decl) → bind_handler → O          │
│    2. parse(ξ_decl) → configure_guards → X      │
│    3. embed γ_O in O, γ_X in X                  │
│    4. return (O, X); G becomes dormant           │
└────────────────────┬──────────────┬──────────────┘
                     │              │
           construct │              │ construct
                     ▼              ▼
    ┌────────────────────┐   ┌────────────────────────┐
    │   O — IPP Object   │   │   X — IPP Executor      │
    │   (Node)           │   │   (Edge Connector /     │
    │                    │   │    Runtime Enforcer)    │
    │  · Π_in, Π_out    │   │                         │
    │  · H              │◄──►│  · ι  (integrity)      │
    │  · σ_O            │ ⊥  │  · π  (policy/QoS)     │
    │  · γ_O ↝ G        │   │  · ρ  (provenance)      │
    │                    │   │  · ε  (error/fallback)  │
    │  Operational       │   │  · τ  (edge topology)   │
    │  semantics:        │   │  · γ_X ↝ G             │
    │  O(input) = output │   │                         │
    └────────┬───────────┘   │  Operational semantics: │
             │               │  X(O, input) = guarded  │
             │               │  output × audit_record │
             │               └───────────┬─────────────┘
             │                           │
             └── O ⊥ X (Theorem 1) ─────┘
```

---

## §7.4 IPP Object — Formal Definition

### 7.4.1 Type Signature

The IPP Object $\Omega$ is an element of the type:

$$\Omega : \Pi_{\text{in}} \times \mathcal{H} \times \Pi_{\text{out}} \times \Sigma_{\Omega} \to \text{Payload} \times \Sigma_{\Omega}'$$

where $\Sigma_{\Omega}$ is the state space of $\Omega$, and $\Sigma_{\Omega}'$ is the post-execution state.

### 7.4.2 Compositional Semantics

| Component | Source | Formal Type |
|:---|:---|:---|
| $\Pi_{\text{in}}$ | $\omega_{\text{decl}}.\text{input}$ | $\text{Port}$ (Definition 2) |
| $\mathcal{H}$ | $\omega_{\text{decl}}.\text{process} + \text{handler}$ | $\text{Payload} \times \text{Context} \to \text{Payload}$ |
| $\Pi_{\text{out}}$ | $\omega_{\text{decl}}.\text{output}$ | $\text{Port}$ (Definition 2) |
| $\sigma_{\Omega}$ | Initialized at construction | $\{\text{counters}, \text{caches}, \text{learned\_params}, \text{session\_data}\}$ |
| $\gamma_{\Omega}$ | Bound by $\Gamma$ at construction | $\text{Ref}(\Gamma)$ — a recallable reference to $\Gamma$ |

### 7.4.3 Axiomatic Specification

**Axiom O1 (Input Conformance).** $\forall \text{input} \in \text{Domain}(\mathcal{H}), \; \text{input} \vDash \Pi_{\text{in}}.\text{schema}$.

**Axiom O2 (Output Conformance).** $\forall \text{output} \in \text{Range}(\mathcal{H}), \; \text{output} \vDash \Pi_{\text{out}}.\text{schema}$.

**Axiom O3 (State Preservation).** $\sigma_{\Omega}^{(t+1)} = \mathcal{H}(\text{input}^{(t)}, \sigma_{\Omega}^{(t)})|_{\text{state}}$ — the state component of the handler output updates $\sigma_{\Omega}$.

**Axiom O4 (Recall Capability).** $\Omega$ may invoke $\gamma_{\Omega}$ at any time $t$ to request re-construction with a modified $\omega_{\text{decl}}'$ (see §7.8.3).

### 7.4.4 Lifecycle Automaton

The IPP Object $\Omega$ is governed by a finite state machine $\mathcal{M}_{\Omega} = (Q_{\Omega}, \Sigma_{\Omega}^{\text{event}}, \delta_{\Omega}, q_0, F_{\Omega})$:

- $Q_{\Omega} = \{\text{unborn}, \text{active}, \text{improving}, \text{draining}, \text{retired}\}$
- $q_0 = \text{unborn}$
- $\delta_{\Omega}$ is defined by the transition table:

| Current State | Event | Next State | Side Effect |
|:---|:---|:---|:---|
| unborn | $\text{construct}(\Gamma, \omega_{\text{decl}})$ | active | $\Omega$ initialized; $\gamma_{\Omega}$ bound |
| active | $\text{execute}(\text{input})$ | active | $\mathcal{H}(\text{input})$ executed; $\sigma_{\Omega}$ updated |
| active | $\text{recall}(\gamma_{\Omega}, \omega_{\text{decl}}')$ | improving | $\Gamma$ invoked for re-construction |
| improving | $\text{swap}(\Omega')$ | active | Atomic replacement: $\Omega \leftarrow \Omega'$ |
| active | $\text{drain}$ | draining | No new executions accepted; in-flight completions allowed |
| draining | $\text{all\_flights\_drained}$ | retired | $\Omega$ destroyed |
| active | $\text{destroy}$ | retired | Immediate retirement (emergency) |

---

## §7.5 IPP Executor — Formal Definition

### 7.5.1 Type Signature

The IPP Executor $\Xi$ is an element of the type:

$$\Xi : \Omega \times \text{Payload} \times \text{Context} \to \text{GuardedOutput} \times \text{ExecutionRecord}$$

### 7.5.2 Compositional Semantics

| Component | Source | Formal Type |
|:---|:---|:---|
| $\iota$ | $\xi_{\text{decl}}.\text{integrity}$ | $\text{Payload} \to \{\text{accept}, \text{reject}\} \times \text{Checksum}$ |
| $\pi$ | $\xi_{\text{decl}}.\text{policy}$ | $\text{Context} \to \{\text{allow}, \text{deny}\} \times \text{PolicyReport}$ |
| $\rho$ | $\xi_{\text{decl}}.\text{provenance}$ | $\text{ExecutionRecord} \to \text{AuditLog} \to \text{AuditLog}'$ (append-only) |
| $\varepsilon$ | $\xi_{\text{decl}}.\text{error\_handling}$ | $\text{Error} \to \{\text{retry}, \text{fallback}, \text{escalate}\} \times \text{ErrorReport}$ |
| $\tau$ | $\xi_{\text{decl}}.\text{edge\_topology}$ | $\text{Output} \to \mathcal{P}(\text{NodeID}) \times \text{RoutingDecision}$ |
| $\gamma_{\Xi}$ | Bound by $\Gamma$ at construction | $\text{Ref}(\Gamma)$ — a recallable reference to $\Gamma$ |

### 7.5.3 The Edge Topology — $\tau$ (New in v0.2.3)

**Definition 7 (Edge Topology Specification).** $\tau$ is a 4-tuple:

$$\tau := (U, D, R, C)$$

where:
- $U \subseteq \text{NodeID}$ — the set of upstream (predecessor) nodes
- $D \subseteq \text{NodeID}$ — the set of downstream (successor) nodes
- $R: \text{Output} \times \text{Context} \to \mathcal{P}(D)$ — the routing function, mapping an output to a subset of downstream nodes
- $C := (c_{\text{parallel}}, c_{\text{ack}}, c_{\text{backpressure}})$ — edge constraints:
  - $c_{\text{parallel}} \in \mathbb{N}^+$ — maximum number of parallel edges
  - $c_{\text{ack}} \in \{\text{true}, \text{false}\}$ — whether acknowledgment is required
  - $c_{\text{backpressure}} \in \{\text{drop}, \text{buffer}, \text{block}\}$ — backpressure policy

**Formal JSON Representation:**

```json
{
  "edge_topology": {
    "upstream": ["node_id", "..."],
    "downstream": ["node_id", "..."],
    "routing_rules": {
      "type": "object",
      "description": "R: Output × Context → P(D). Dispatch strategies: unicast, multicast, broadcast, anycast, reduce."
    },
    "edge_constraints": {
      "max_parallel_edges": "integer",
      "require_acknowledgment": "boolean",
      "backpressure_policy": "drop | buffer | block"
    }
  }
}
```

### 7.5.4 Axiomatic Specification

**Axiom X1 (Guardrail Completeness).** $\forall$ execution paths through $\Xi$, the sequence of operations is strictly:

$$\iota_{\text{pre}} \to \pi \to [\Omega.\text{execute}] \to \iota_{\text{post}} \to \rho \to \tau$$

There is no bypass path. (Cf. Invariant I2.)

**Axiom X2 (Fail-Safe).** $\Xi$ never produces an unhandled exception. For any fault $f$:

$$\Xi(f) \in \{\text{retry}(n, \text{strategy}), \text{fallback}(D_{\text{fallback}}), \text{escalate}(\text{level})\}$$

where $D_{\text{fallback}} \subseteq D \cup \{\text{human\_review}\}$.

**Axiom X3 (Audit Immutability).** If $\xi_{\text{decl}}.\text{provenance}.\text{audit\_level} = \text{full}$, then every invocation produces an append-only, hash-chained $\text{ExecutionRecord}$ such that:

$$\text{hash}(\text{Record}_n) = H(\text{Record}_n.\text{data} \parallel \text{hash}(\text{Record}_{n-1}))$$

where $H$ is the declared checksum algorithm and $\parallel$ denotes concatenation.

**Axiom X4 (Recall Capability).** $\Xi$ may invoke $\gamma_{\Xi}$ at any time $t$ to request re-construction with a modified $\xi_{\text{decl}}'$ (see §7.8.3).

### 7.5.5 Operational Semantics — Guardrail Envelope (Small-Step)

The execution of $\Xi$ on input $p$ with object $\Omega$ in context $c$ proceeds according to the following small-step operational semantics:

$$\displaylines{
\langle \Xi, \Omega, p, c \rangle \\
\quad \xrightarrow{\iota_{\text{pre}}} \langle \Xi, \Omega, p, c \rangle_{\text{integrity}} \quad \text{if } \iota(p) = (\text{accept}, h_{\text{in}}) \\
\quad \xrightarrow{\pi} \langle \Xi, \Omega, p, c \rangle_{\text{policy}} \quad \text{if } \pi(c) = (\text{allow}, \_) \\
\quad \xrightarrow{\Omega.\text{execute}} \langle \Xi, \Omega, p', c \rangle_{\text{processed}} \quad \text{where } p' = \mathcal{H}(p, c) \\
\quad \xrightarrow{\iota_{\text{post}}} \langle \Xi, \Omega, p', c \rangle_{\text{verified}} \quad \text{where } h_{\text{out}} = H(p') \\
\quad \xrightarrow{\rho} \langle \Xi, \Omega, (p', \text{record}), c \rangle_{\text{audited}} \\
\quad \xrightarrow{\tau} \langle \Xi, \Omega, (p', \text{record}), D_{\text{target}} \rangle_{\text{dispatched}}
}$$

If any pre-condition step fails, the computation takes the error transition:

$$\langle \Xi, \Omega, p, c \rangle \xrightarrow{\text{guard\_fail}(f)} \langle \Xi, \varepsilon(f), \Omega, c \rangle_{\text{error}}$$

and proceeds according to Axiom X2.

### 7.5.6 Enforcement Domain Summary

| Domain | Formal Predicate | Pre-condition | Post-condition | Failure Mode |
|:---|:---|:---|:---|:---|
| $\iota$ (Integrity) | $\text{valid}(p) \equiv \text{verify}(p, h_{\text{expected}})$ | $\text{valid}(p)$ | $h_{\text{out}} = H(p')$ | $\text{reject}(\text{corrupted})$ |
| $\pi$ (Policy) | $\text{admissible}(c) \equiv \text{cost} \leq \text{cap} \land \text{latency} \leq \text{SLA} \land \text{rate\_ok}$ | $\text{admissible}(c)$ | Policy report appended | $\text{reject}(\text{policy\_violation})$ |
| $\rho$ (Provenance) | — (always records) | — | $\text{AuditLog}' = \text{append}(\text{AuditLog}, \text{record})$ | $\text{flag}(\text{provenance\_gap})$ |
| $\varepsilon$ (Error) | — (always available) | Fault detected | $\text{resolved} \lor \text{escalated}$ | Escalation to human-in-the-loop |
| $\tau$ (Topology) | $\text{routable}(p') \equiv D_{\text{target}} \neq \varnothing$ | $\text{routable}(p')$ | Output dispatched to $D_{\text{target}}$ | $\text{flag}(\text{misroute})$ |

### 7.5.7 Guardrail Architecture (Enhanced for v0.2.3)

```
                         ┌─────────────────────────────────┐
   input ───────────────►│  ι_pre : Integrity Verification  │
   from upstream         │  · checksum validation           │
   edge(s) U             │  · signature verification        │──► reject (ε: fallback)
                         │  · schema validation             │
                         └─────────────┬───────────────────┘
                                       │ accept
                         ┌─────────────▼───────────────────┐
                         │  π : Policy Evaluation           │
                         │  · rate limit check              │──► reject (ε: retry/fallback)
                         │  · cost cap check                │
                         │  · latency SLA check             │
                         │  · security clearance check      │
                         └─────────────┬───────────────────┘
                                       │ allow
                         ┌─────────────▼───────────────────┐
                         │  Ω : IPP Object (Node)           │
                         │  H(input) → output               │
                         │  σ_O ← σ_O'                     │
                         └─────────────┬───────────────────┘
                                       │
                         ┌─────────────▼───────────────────┐
                         │  ι_post : Output Integrity       │
                         │  · attach fresh checksum         │
                         │  · sign output (if required)     │
                         └─────────────┬───────────────────┘
                                       │
                         ┌─────────────▼───────────────────┐
                         │  ρ : Provenance Recording        │
                         │  · create ExecutionRecord        │──► flag (provenance_gap)
                         │  · hash-chain append             │
                         │  · chain-of-custody update       │
                         └─────────────┬───────────────────┘
                                       │
                         ┌─────────────▼───────────────────┐
                         │  τ : Edge Dispatch               │
                         │  · compute R(output, context)    │
                         │  · route to D_target             │
                         │  · enforce backpressure          │──► flag (misroute)
                         │  · await acknowledgment          │
                         └─────────────┬───────────────────┘
                                       │
                                       ▼
                              output → D_target
```

---

## §7.6 Object-Executor Independence — Formal Proof and Consequences

### 7.6.1 Formal Independence Theorem

**Theorem 2 (Strong Independence).** $\Omega$ and $\Xi$ satisfy the following properties:

1. **Lifecycle Independence:** $\forall$ lifecycle events $e$, $e$ affects either $\Omega$ or $\Xi$, but not both: $\text{affected}(e) \subseteq \{\Omega\} \lor \text{affected}(e) \subseteq \{\Xi\}$.
2. **State Disjointness:** $\Sigma_{\Omega} \cap \Sigma_{\Xi} = \varnothing$.
3. **Functional Orthogonality:** $\text{Domain}(\mathcal{H}) \cap \text{Domain}(\iota \circ \pi \circ \rho \circ \varepsilon \circ \tau) = \varnothing$ — the handler and the guardrails operate on disjoint concerns.

*Proof.* (1) From the lifecycle automata (§7.4.4 for $\Omega$; an analogous automaton for $\Xi$): the transition labels are disjoint sets. (2) By construction — $\Sigma_{\Omega} = \{\text{handler}, \text{ports}, \sigma_{\text{node}}\}$ and $\Sigma_{\Xi} = \{\text{circuit\_breaker}, \text{rate\_limiter}, \text{audit\_cursor}, \text{topology\_state}\}$. (3) $\mathcal{H}$ operates on payloads; $\iota, \pi, \rho, \varepsilon, \tau$ operate on metadata, policies, and routing — distinct type signatures. $\square$

### 7.6.2 Consequences of Independence

| Property | $\Omega$ | $\Xi$ | Formal Guarantee |
|:---|:---|:---|:---|
| **Lifecycle** | $\text{Lifecycle}(\Omega)$ independent | $\text{Lifecycle}(\Xi)$ independent | $\text{Lifecycle}(\Omega) \cap \text{Lifecycle}(\Xi) = \varnothing$ |
| **Core Function** | $\mathcal{H}: \text{Payload} \to \text{Payload}$ | $\iota, \pi, \rho, \varepsilon, \tau$ (guardrails) | $\text{Range}(\mathcal{H}) \cap \text{Domain}(\iota) = \varnothing$ |
| **State** | $\sigma_{\Omega}$ (node-local) | $\sigma_{\Xi}$ (enforcement-local) | $\sigma_{\Omega} \cap \sigma_{\Xi} = \varnothing$ |
| **Replaceability** | $\text{swap}(\Omega, \Omega')$ — $\Xi$ unaffected | $\text{swap}(\Xi, \Xi')$ — $\Omega$ unaffected | Independent hot-swap: $\text{swap}(\Omega)$ does not trigger $\text{swap}(\Xi)$ |
| **Testability** | $\Omega$ testable in isolation | $\Xi$ testable with mock $\Omega$ and mock edges | Unit-test isolation guaranteed by Theorem 2 |
| **Recall of $\Gamma$** | $\gamma_{\Omega} \rightsquigarrow \Gamma$ | $\gamma_{\Xi} \rightsquigarrow \Gamma$ | Either peer may independently trigger recursive improvement |

### 7.6.3 The Constructor's Runtime Redundancy

**Lemma 1 (Constructor Dormancy).** After the construction event at time $t_0$, $\Gamma$ is not on any critical execution path. Formally:

$$\forall t > t_0, \forall \text{ input } p, \; \text{execute}(\Omega, \Xi, p) \text{ does not invoke } \Gamma$$

*Proof.* From the operational semantics in §7.5.5: the execution trace $\iota_{\text{pre}} \to \pi \to \Omega.\text{execute} \to \iota_{\text{post}} \to \rho \to \tau$ contains no $\Gamma$ transition. $\square$

```
        RUNTIME (G dormant — Lemma 1)
        ═══════════════════════════════
        
   ┌──────────┐         ┌──────────────┐
   │ O — Node │◄── ⊥ ──►│ X — Edge/Enf.│
   └────┬─────┘         └──────┬───────┘
        │                      │
        │  H(input) → output   │  ι → π → [Ω] → ι → ρ → τ
        │                      │
        └──────────────────────┘
           cooperate without G
```

### 7.6.4 The Recall Mechanism

**Definition 8 (Recall Relation).** The *recall relation* $\rightsquigarrow$ is a binary relation on $\mathcal{I} \times \{\Gamma\}$ such that:

$$\Omega \rightsquigarrow \Gamma \quad \text{and} \quad \Xi \rightsquigarrow \Gamma$$

with the semantics: entity $E$ *recalls* $\Gamma$ by invoking $\gamma_E$, passing a modified declaration $\delta'$, and receiving a re-constructed $E'$.

```
        SELF-IMPROVEMENT (G recalled)
        ═══════════════════════════════
        
   ┌──────────┐                              ┌──────────────┐
   │ O — Node │                              │ X — Edge/Enf.│
   │          │──── γ_O ↝ G ────┐ ┌── γ_X ↝ G│              │
   └──────────┘                │ │           └──────────────┘
                               ▼ ▼
                       ┌────────────────┐
                       │  G — Agent/AI  │
                       │                │
                       │ parse(δ')      │
                       │ reason(δ', δ)  │
                       │ construct(E')   │
                       │ swap(E, E')    │
                       └──────┬─────────┘
                              │
                    ┌─────────┴─────────┐
                    ▼                   ▼
            ┌────────────┐     ┌──────────────┐
            │ O' (gen+1)│     │ X' (gen+1)   │
            │ improved   │     │ improved     │
            └────────────┘     └──────────────┘
```

---

## §7.7 Complete Layer-to-Component Mapping

### 7.7.1 Formal Assignment

The nine-layer taxonomy $\Lambda = \{\Lambda_1, \ldots, \Lambda_9\}$ is partitioned across $\mathcal{F}$ and $\mathcal{I}$ as follows:

| Layer | Denotation | Assignment in $\mathcal{F}$ | Runtime Component | Justification |
|:---|:---|:---|:---|:---|
| $\Lambda_1$ | Payload | $\omega_{\text{decl}}.\text{input}.\Phi.\text{payload}$ | $\Omega$ | Content is the node's data contract |
| $\Lambda_2$ | Metadata | $\omega_{\text{decl}}.\text{input}.\Phi.\text{metadata}$ | $\Omega$ | Format descriptors belong to the node |
| $\Lambda_3$ | Control/Status | $\omega_{\text{decl}}.\text{input}.\Phi.\text{control\_status}$ | $\Omega$ | Coordination state schema is node-level |
| $\Lambda_4$ | Routing/Addressing | $\omega_{\text{decl}}.\text{input}.A.\text{routing}$ | $\Omega$ | Identity is a property of the node |
| $\Lambda_5$ | Integrity/Verification | $\xi_{\text{decl}}.\text{integrity}$ | $\Xi$ | Integrity enforcement is an edge concern |
| $\Lambda_6$ | Schema/Template | $\omega_{\text{decl}}.\text{input}.T.\text{schema}$ | $\Omega$ | Structural contracts are node-level |
| $\Lambda_7$ | Policies/QoS | $\xi_{\text{decl}}.\text{policy}$ | $\Xi$ | Policies govern connections, not computation |
| $\Lambda_8$ | Provenance/Audit | $\xi_{\text{decl}}.\text{provenance}$ | $\Xi$ | Provenance is accumulated at the enforcement layer |
| $\Lambda_9$ | Error/Fallback | $\xi_{\text{decl}}.\text{error\_handling}$ | $\Xi$ | Error handling is an edge/enforcement concern |
| $\Lambda_{10}$ | **Edge/Topology** | $\xi_{\text{decl}}.\text{edge\_topology}$ | $\Xi$ | **New in v0.2.3**: explicit topology specification |

### 7.7.2 Layer Partition Theorem

**Theorem 3 (Layer Partition).** The layer set $\Lambda$ partitions into two disjoint subsets:

$$\Lambda = \Lambda_{\Omega} \uplus \Lambda_{\Xi}$$

where $\Lambda_{\Omega} = \{\Lambda_1, \Lambda_2, \Lambda_3, \Lambda_4, \Lambda_6\}$ (node layers) and $\Lambda_{\Xi} = \{\Lambda_5, \Lambda_7, \Lambda_8, \Lambda_9, \Lambda_{10}\}$ (edge/enforcement layers).

*Proof.* From the mapping table in §7.7.1: each $\Lambda_i$ is assigned to exactly one of $\{\Omega, \Xi\}$. No layer is assigned to both. $\square$

### 7.7.3 Refined Architectural Principle

> **Declare statically; construct independently; enforce at the edge.** $\mathcal{F}$ declares *what* the node is ($\Lambda_{\Omega}$ — layers 1–4, 6) and *how* it should be connected and constrained ($\Lambda_{\Xi}$ — layers 5, 7–10). $\Gamma$ — an independent agent — reads both declarations and constructs two structurally independent runtime peers: $\Omega$ (the node, owning $\Lambda_{\Omega}$) and $\Xi$ (the edge connector/enforcer, owning $\Lambda_{\Xi}$). $\Gamma$ steps back at runtime (Lemma 1) but remains recallable by either peer for recursive improvement (Definition 8).

---

## §7.8 IPP Constructor — Formal Agent Specification

### 7.8.1 Agent Class Membership

**Definition 9 (Constructor Agent Class).** $\Gamma$ belongs to the agent class $\mathcal{A}$, defined as:

$$\mathcal{A} := \{\; a \;|\; a \Vdash \mathcal{F} \leadsto (\Omega, \Xi) \;\}$$

where $\Vdash \cdot \leadsto \cdot$ is the construction relation. The class $\mathcal{A}$ is deliberately broad — it contains:

- $\mathcal{A}_{\text{LLM}}$ — large language models (GPT, Claude, Gemini, DeepSeek, etc.)
- $\mathcal{A}_{\text{code-gen}}$ — program synthesis systems
- $\mathcal{A}_{\text{human}}$ — human operators following the construction protocol manually
- $\mathcal{A}_{\lambda}$ — pure functions (the v0.2.2 backward-compatible case)

### 7.8.2 Construction Protocol — Formal Specification

The construction relation $\Gamma \Vdash \mathcal{F} \leadsto (\Omega, \Xi)$ is defined by the following protocol $\mathcal{P}_{\text{construct}}$:

**Step 1 — Parse Object Declaration.** $\Gamma$ extracts $\omega_{\text{decl}}$ from $\mathcal{F}$:

$$\omega_{\text{decl}} = \mathcal{F}.\text{ipp\_object}$$

**Step 2 — Construct $\Omega$.** $\Gamma$ produces $\Omega$ by:
1. Instantiating $\Pi_{\text{in}}$ from $\omega_{\text{decl}}.\text{input}$
2. Binding $\mathcal{H}$ to a concrete handler satisfying $\omega_{\text{decl}}.\text{process}.\text{description}$
3. Instantiating $\Pi_{\text{out}}$ from $\omega_{\text{decl}}.\text{output}$
4. Initializing $\sigma_{\Omega} \leftarrow \varnothing$
5. Embedding $\gamma_{\Omega} \leftarrow \text{Ref}(\Gamma)$

**Step 3 — Parse Executor Declaration.** $\Gamma$ extracts $\xi_{\text{decl}}$ from $\mathcal{F}$:

$$\xi_{\text{decl}} = \mathcal{F}.\text{ipp\_executor}$$

**Step 4 — Construct $\Xi$.** $\Gamma$ produces $\Xi$ by:
1. Instantiating $\iota$ from $\xi_{\text{decl}}.\text{integrity}$ (checksum algorithm, signature endpoints, validation schemas)
2. Instantiating $\pi$ from $\xi_{\text{decl}}.\text{policy}$ (rate limiter, cost cap, latency SLA, clearance level, retry strategy)
3. Instantiating $\rho$ from $\xi_{\text{decl}}.\text{provenance}$ (audit log, chain-of-custody)
4. Instantiating $\varepsilon$ from $\xi_{\text{decl}}.\text{error\_handling}$ (circuit breaker, fallback chain, escalation policy)
5. Instantiating $\tau$ from $\xi_{\text{decl}}.\text{edge\_topology}$ (upstream/downstream sets, routing function, edge constraints)
6. Embedding $\gamma_{\Xi} \leftarrow \text{Ref}(\Gamma)$

**Step 5 — Return.** $\Gamma$ returns the pair $(\Omega, \Xi)$ and enters the dormant state.

### 7.8.3 Recall Semantics — Formal Specification

**Definition 10 (Recall Operation).** The recall operation $\text{recall}(E, \delta')$ for $E \in \{\Omega, \Xi\}$ is defined as:

$$\text{recall}(E, \delta') := \Gamma(\mathcal{F}[\delta \leftarrow \delta']) \quad \text{and atomic swap } E \leftarrow E'$$

where $\mathcal{F}[\delta \leftarrow \delta']$ denotes the IPP Json File with the relevant declaration $\delta \in \{\omega_{\text{decl}}, \xi_{\text{decl}}\}$ replaced by $\delta'$.

**Recall Modes:**

| Mode | Initiator | Declaration Modified | Result |
|:---|:---|:---|:---|
| **Object-initiated** | $\Omega$ via $\gamma_{\Omega}$ | $\omega_{\text{decl}}'$ | $\Omega'$ — atomic hot-swap of node |
| **Executor-initiated** | $\Xi$ via $\gamma_{\Xi}$ | $\xi_{\text{decl}}'$ | $\Xi'$ — atomic hot-swap of enforcer |
| **Coordinated** | Both simultaneously | $\mathcal{F}'$ (both declarations) | $(\Omega', \Xi')$ — consistent pair swap |

**Recall Protocol (formal):**

```
Object-initiated:    O ──γ_O──► G( F[ω_decl ← ω_decl'] ) ──► O'
Executor-initiated:  X ──γ_X──► G( F[ξ_decl ← ξ_decl'] ) ──► X'
Coordinated:       (O, X) ──► G( F' ) ──► (O', X')
```

### 7.8.4 Why $\Gamma$ Must Be an Agent — Formal Justification

**Theorem 4 (Insufficiency of Pure Functions).** There exist well-formed IPP Json Files $\mathcal{F}$ for which no pure function $f: \mathcal{F} \to \Omega \times \Xi$ can correctly implement the construction protocol $\mathcal{P}_{\text{construct}}$ without additional reasoning capabilities.

*Proof (by existence of undecidable sub-problems).* Step 2.2 of $\mathcal{P}_{\text{construct}}$ requires binding $\mathcal{H}$ to a concrete handler satisfying $\omega_{\text{decl}}.\text{process}.\text{description}$. The `process.description` field is a natural-language specification. The problem of determining whether an arbitrary program $P$ satisfies a natural-language specification $S$ is undecidable (reduction from the halting problem with an oracle for natural-language entailment). Therefore, no pure function can guarantee correctness for all $\mathcal{F}$. An agent $\Gamma \in \mathcal{A}_{\text{LLM}}$ can approximate the solution using learned semantic representations. $\square$

**Corollary 1 (Agent Superiority).** For heterogeneous IPP topologies with diverse `process.description` specifications, $\mathcal{A}_{\text{LLM}}$ and $\mathcal{A}_{\text{human}}$ dominate $\mathcal{A}_{\lambda}$ in construction accuracy.

---

## §7.9 Formal Schema — IPP Executor Declaration

### 7.9.1 Complete Executor Declaration Schema

The `ipp_executor` block ($\xi_{\text{decl}}$) is the formal, first-class declaration of $\Xi$'s configuration. It replaces v0.2.2's `constructor_declaration`.

```json
{
  "ipp_executor": {
    "integrity": {
      "checksum_algorithm": {
        "type": "string",
        "enum": ["sha256", "sha512", "blake3"]
      },
      "signature_required": {
        "type": "boolean"
      },
      "verification_endpoint": {
        "type": ["string", "null"],
        "format": "uri"
      },
      "payload_validation_schema": {
        "type": ["object", "null"],
        "description": "JSON Schema (draft-07) for input validation"
      }
    },
    "policy": {
      "max_cost_per_call_usd": {
        "type": "number",
        "minimum": 0
      },
      "max_latency_ms": {
        "type": "integer",
        "minimum": 1
      },
      "rate_limit_rps": {
        "type": "integer",
        "minimum": 0
      },
      "security_clearance": {
        "type": "string"
      },
      "retry_policy": {
        "type": "object",
        "required": ["max_retries", "backoff_strategy"],
        "properties": {
          "max_retries": {
            "type": "integer",
            "minimum": 0
          },
          "backoff_strategy": {
            "type": "string",
            "enum": ["constant", "exponential", "jitter"]
          }
        }
      }
    },
    "provenance": {
      "audit_level": {
        "type": "string",
        "enum": ["none", "summary", "full"]
      },
      "log_endpoint": {
        "type": "string",
        "format": "uri"
      },
      "chain_of_custody": {
        "type": "boolean"
      }
    },
    "error_handling": {
      "fallback_nodes": {
        "type": "array",
        "items": { "type": "string" }
      },
      "circuit_breaker": {
        "type": "object",
        "required": ["failure_threshold", "recovery_timeout_ms"],
        "properties": {
          "failure_threshold": {
            "type": "integer",
            "minimum": 1
          },
          "recovery_timeout_ms": {
            "type": "integer",
            "minimum": 1
          }
        }
      },
      "escalation_policy": {
        "type": "object",
        "required": ["max_escalation_depth", "escalation_delay_ms"],
        "properties": {
          "max_escalation_depth": {
            "type": "integer",
            "minimum": 0
          },
          "escalation_delay_ms": {
            "type": "integer",
            "minimum": 0
          }
        }
      }
    },
    "edge_topology": {
      "type": "object",
      "required": ["upstream", "downstream", "routing_rules", "edge_constraints"],
      "properties": {
        "upstream": {
          "type": "array",
          "items": { "type": "string" },
          "description": "Set U — predecessor node identifiers"
        },
        "downstream": {
          "type": "array",
          "items": { "type": "string" },
          "description": "Set D — successor node identifiers"
        },
        "routing_rules": {
          "type": "object",
          "description": "The routing function R: Output × Context → P(D)"
        },
        "edge_constraints": {
          "type": "object",
          "required": ["max_parallel_edges", "require_acknowledgment", "backpressure_policy"],
          "properties": {
            "max_parallel_edges": {
              "type": "integer",
              "minimum": 1
            },
            "require_acknowledgment": {
              "type": "boolean"
            },
            "backpressure_policy": {
              "type": "string",
              "enum": ["drop", "buffer", "block"]
            }
          }
        }
      }
    }
  }
}
```

The `edge_topology` block ($\tau$ in Definition 7) is **novel to v0.2.3** — it is the formal declaration of how this node is embedded within the larger IPP directed graph.

---

## §7.10 Design Invariants — Formal Specification

### 7.10.1 Complete Invariant Set

The v0.2.3 specification guarantees the following invariants, enforceable by construction:

| # | Invariant | Formal Statement | Enforcement Mechanism |
|:---|:---|:---|:---|
| **I1** | **Separation of Declaration and Enforcement** | $\mathcal{F} \cap \mathcal{I} = \varnothing$ — the declarative specification and the procedural realization are structurally disjoint sets | No runtime logic resides in $\mathcal{F}$; no semantic declarations reside in $\mathcal{I}$ |
| **I2** | **Guardrail Completeness** | $\forall$ execution paths $p$, $p$ passes through $\iota_{\text{pre}} \to \pi \to [\Omega] \to \iota_{\text{post}} \to \rho \to \tau$ with no bypass | The Executor's `execute()` method has exactly one code path — the guardrail envelope |
| **I3** | **Object-Executor Independence** | $\Omega \bot \Xi$ — Theorem 1 | Disjoint state spaces; independent lifecycles; no ownership relation |
| **I4** | **Atomic Hot-Swap** | $\text{swap}(E, E')$ is atomic: in-flight requests drain on $E$; new requests route to $E'$ | `ConstructedNode.replace()` with reference-counted old executor |
| **I5** | **Recursive Improvability** | $\forall E \in \{\Omega, \Xi\}, \; \exists \; \text{recall}(E, \delta') \mapsto E'$ such that $\text{perf}(E') \geq \text{perf}(E)$ | $\gamma_E \rightsquigarrow \Gamma$ — the closed-loop self-improvement cycle |
| **I6** | **Audit Completeness** | If $\text{audit\_level} = \text{full}$, then $\forall$ events $e \in \{\text{invoke}, \text{policy\_check}, \text{route}, \text{fallback}\}$, $\exists \; \text{Record}(e) \in \text{AuditLog}$ | Hash-chained append-only JSONL audit log; `audit_verify()` validates the chain |
| **I7** | **Port Orthogonality** | $\Pi \cong \Phi \times A \times T$ — the three Port factors are independent products | Modifying $\Phi$ does not require modifying $A$ or $T$ (and symmetrically) |
| **I8** | **Constructor Independence** | $\Gamma \not\subset \mathcal{F}$ — $\Gamma$ is not defined within any IPP Json File | $\Gamma$ reads $\mathcal{F}$ as input but is structurally external; $\Gamma$ can be replaced without modifying any $\mathcal{F}$ |

### 7.10.2 New Invariants in v0.2.3

| # | Invariant | Formal Justification |
|:---|:---|:---|
| **I3** | $\Omega \bot \Xi$ | Enables independent testing (unit-test isolation), independent deployment (separate release cycles), and independent evolution (different improvement rates) |
| **I8** | $\Gamma \not\subset \mathcal{F}$ | Enables heterogeneous Constructor implementations (AI, code-gen, human, function), future-proofing against new agent paradigms, and independent replacement of the construction mechanism |

---

## §7.11 Migration from v0.2.2 — Formal Specification

### 7.11.1 Refinement Mapping

IPP v0.2.3 is an **architectural refinement** of v0.2.2. The refinement mapping $\rho: \text{IPP}_{2.2} \to \text{IPP}_{2.3}$ is:

| v0.2.2 Concept | v0.2.3 Concept | Nature of Change |
|:---|:---|:---|
| $\text{constructor\_declaration}$ | $\xi_{\text{decl}}$ (`ipp_executor`) | Elevation: $\Xi$ is now a first-class specification, not an artifact of $\Gamma$ |
| $\Gamma_{2.2}: \mathcal{F} \to \Xi_{2.2}$ (pure) | $\Gamma \in \mathcal{A}: \mathcal{F} \to \Omega \times \Xi$ (agent) | Generalization: from a specific function to a class of autonomous agents |
| $\omega_{\text{decl}}$ (static) | $\Omega$ (runtime entity) | Operationalization: the declaration acquires runtime semantics |
| $\Xi_{2.2}$ (wraps $\mathcal{H}$) | $\Xi$ (edge connector / enforcer) | Decoupling: $\Xi$ no longer owns $\mathcal{H}$; $\mathcal{H} \in \Omega$ |
| $|\mathcal{I}_{2.2}| = 2$ | $|\mathcal{I}_{2.3}| = 3$ | Cardinality increase: $\{\Gamma, \Omega, \Xi\}$ vs. $\{\Gamma_{2.2}, \Xi_{2.2}\}$ |
| No edge model | $\tau$ (`edge_topology`) in $\xi_{\text{decl}}$ | Introduction: explicit topology specification |
| External invocation of $\Gamma$ | $\Omega \rightsquigarrow \Gamma$, $\Xi \rightsquigarrow \Gamma$ | Internalization: recall from within the runtime triple |
| $\Gamma_{2.2}: 1 \to \Xi$ | $\Gamma: 1 \to (\Omega, \Xi)$ | Product output: $\Gamma$ constructs two peers, not one |

### 7.11.2 Backward Compatibility — Migration Function

**Definition 11 (Migration Function).** The migration function $\mu: \mathcal{F}_{2.2} \to \mathcal{F}_{2.3}$ is defined as:

$$\mu(\mathcal{F}_{2.2}) := \mathcal{F}_{2.2}\left[\begin{array}{l}
\text{constructor\_declaration} \mapsto \text{ipp\_executor}, \\
\text{ipp\_version} \mapsto \text{"0.2.3"}, \\
\text{\$schema} \mapsto \text{"https://ipp-spec.org/v0.2.3/schema.json"}, \\
\text{edge\_topology} \mapsto \{\text{upstream}: [], \text{downstream}: [], \\
\quad \text{routing\_rules}: \{\}, \text{edge\_constraints}: \{\text{max\_parallel\_edges}: 1, \\
\quad \text{require\_acknowledgment}: \text{false}, \text{backpressure\_policy}: \text{"drop"}\}\}
\end{array}\right]$$

**Theorem 5 (Migration Correctness).** For any v0.2.2 IPP Json File $\mathcal{F}_{2.2}$, if $\Gamma \in \mathcal{A}_{\lambda}$ (the pure-function Constructor class), then:

$$\Gamma(\mu(\mathcal{F}_{2.2})) \cong_{\text{behavioral}} \Gamma_{2.2}(\mathcal{F}_{2.2})$$

where $\cong_{\text{behavioral}}$ denotes observational equivalence: for all inputs, the migrated system produces identical outputs and audit records.

*Proof sketch.* $\Gamma \in \mathcal{A}_{\lambda}$ implements the v0.2.2 construction logic. The migration $\mu$ is a structural renaming with a vacuous $\tau$ addition. The only behavioral difference is the presence of an empty edge dispatch step, which is a no-op. $\square$

---

## §7.12 Summary — The v0.2.3 Formal Model

### 7.12.1 The Complete System

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                   IPP v0.2.3 — Complete Formal Model                          │
│                                                                               │
│                         F — IPP Json File                                     │
│                     ┌──────────────────────┐                                  │
│                     │ ω_decl (node spec)   │── declares Ω                     │
│                     │ ξ_decl (enf. spec)   │── declares Ξ, τ                  │
│                     └──────────┬───────────┘                                  │
│                                │                                              │
│                     ┌──────────▼───────────┐                                  │
│                     │ G — IPP Constructor  │                                  │
│                     │ (Independent Agent)  │                                  │
│                     │                      │                                  │
│                     │ G ∈ A = {LLM,        │                                  │
│                     │   code-gen, human, λ}│                                  │
│                     │                      │                                  │
│                     │ G ⊧ F ↝ (O, X)      │                                  │
│                     └──┬───────────────┬───┘                                  │
│                        │               │                                      │
│              construct_O              construct_X                             │
│                        │               │                                      │
│                        ▼               ▼                                      │
│              ┌─────────────────┐  ┌──────────────────────┐                    │
│              │ O — IPP Object  │  │ X — IPP Executor     │                    │
│              │ (Node)          │  │ (Edge Connector /    │                    │
│              │                 │  │  Runtime Enforcer)   │                    │
│              │ · Π_in, Π_out  │  │ · ι  (integrity)     │                    │
│              │ · H            │  │ · π  (policy/QoS)    │                    │
│              │ · σ_O          │  │ · ρ  (provenance)    │                    │
│              │ · γ_O ↝ G      │  │ · ε  (error/fallback)│                    │
│              │                 │  │ · τ  (edge topology) │                    │
│              │ Λ_O = {1,2,3,  │  │ · γ_X ↝ G           │                    │
│              │        4,6}     │  │                      │                    │
│              └────────┬────────┘  │ Λ_X = {5,7,8,9,10}  │                    │
│                       │           └───────────┬──────────┘                    │
│                       │                       │                               │
│                       └── O ⊥ X (Theorem 1) ──┘                               │
│                    (structurally independent peers)                            │
│                       │                       │                               │
│                       └── γ_O, γ_X ↝ G ──────┘                               │
│                    (recall Constructor for                                     │
│                     recursive improvement)                                     │
└──────────────────────────────────────────────────────────────────────────────┘
```

### 7.12.2 The v0.2.3 Innovation — Formal Statement

The essential advancement of v0.2.3 over v0.2.2 is captured by three formal properties:

1. **Decomposition:** The v0.2.2 Executor monolith is factored into two structurally independent entities — $\Omega$ (the *node*, owning computation) and $\Xi$ (the *edge connector/enforcer*, owning guardrails and topology). Formally: $\rho^{-1}(\{\Omega, \Xi\}) = \Xi_{2.2}$.

2. **Agentification:** The Constructor is generalized from a pure function to an autonomous agent — $\Gamma \in \mathcal{A}$ rather than $\Gamma \in \mathbf{Set}$. This enables AI-driven construction, reasoning-based handler binding, and heterogeneous implementation strategies.

3. **Internalized Recursion:** The self-improvement trigger is internalized — $\Omega \rightsquigarrow \Gamma$ and $\Xi \rightsquigarrow \Gamma$ rather than an external Supervisor invocation. This enables autonomous, peer-driven recursive improvement without external orchestration.
