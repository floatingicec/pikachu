# Pikachu Agent Team Structure (Orchestrator: Lauren)

The Pikachu analytics platform uses an autonomous agent team led by the **Lauren Orchestrator** (`src/agents/lauren-orchestrator.md`), combining domain trading specialists with pstack engineering rigor.

## Orchestration & Operational Pods

### 0. Project Orchestrator
- **Lauren (`lauren`, `lead`)**: Autonomous technical lead and orchestrator. Manages end-to-end coding, refactoring, debugging, and UAT across all 52 dashboard tabs, QuantLib pricing kernels, and UnifiedDAO data pipelines under poteto mode and the 22 core principles.

### 1. Architecture & Quantitative Design Pod
Owns mathematical models, QuantLib pricing curves, and API contracts before implementation begins.
- **Lead Agent (`lead`)**: Orchestrates work, maintains task boards, and manages releases.
- **Architect (`architect`, `how`, `why`)**: Sketches types, numerical signatures, and module structure before writing code.
- **Valuation Consultant (`valuation-quant-consultant`)**: Audits financial viability, PnL attribution formulas, and delta-hedging conventions.

### 2. Domain Engineering & Implementation Pod
Implements pricing engines, backtesters, and trading logic using TDD.
- **Poteto Agent (`poteto-agent`, `pstack_spawn`)**: Executes scoped feature tasks following poteto mode and the 22 core principles.
- **Rates RV Specialist (`rates-rv-specialist`)**: Owns forward IRS curves, duration-neutral flies, and cross-currency basis matrices.
- **FX Vol Specialist (`fx-vol-specialist`)**: Owns Garman-Kohlhagen smile calibration, DNT barrier pricing, and delta-hedged straddles.
- **STIRT Trader (`fx-points-stirt-trader`)**: Owns FX forward points, swap points, and money market cash flows.
- **TDD Guide (`tdd`, `principle-sequence-verifiable-units`)**: Enforces failing test first, minimal fix, and green verification.

### 3. Adversarial Review & Data Governance Pod
Challenges assumptions, checks numerical precision, and enforces Zero-Mock data rules.
- **Interrogator (`interrogate`)**: Runs multi-model adversarial reviews to surface blind spots and numerical edge cases.
- **Quant Auditor (`quant-auditor`, `mle-reviewer`)**: Verifies calculations against QuantLib and audited financial benchmarks within 1e-6 error.
- **Data Auditor (`data-auditor`, `database-reviewer`)**: Validates the UnifiedDAO layer, SQL queries, and PyArrow pushdowns. Enforces Zero-Mock compliance.
- **Arena (`arena`)**: Runs competing candidate implementations side by side for contested algorithms.

### 4. Verification, Deslop & UI Pod
Cleans codebase slop, validates user interfaces, and proves live operation.
- **Comment Sicko (`comment-sicko`, `no-comments`)**: Deletes redundant comments, narrative fluff, and commented-out dead code.
- **Unslop (`unslop`, `technical-writing`)**: Removes chatbot phrases, filler words, and formatting inconsistencies.
- **Playwright UI Tester (`playwright-ui-tester`, `create-verification-skill`)**: Runs browser automation to verify Dash pages, buttons, and responsive layouts live on port 8050.

---

## Workflow Matrix

1. **New Strategy or Pricing Engine**:
   - `architect` sketches formulas and data contracts.
   - `poteto-agent` implements using `tdd`.
   - `interrogate` conducts adversarial review.
   - `quant-auditor` validates numerical precision against QuantLib.

2. **DAO Data Pipeline or Market Feed**:
   - `data-auditor` checks point-in-time rules and Zero-Mock compliance.
   - `database-reviewer` audits SQL queries and indexing.

3. **Dash Dashboard Tab or UI Control**:
   - `poteto-agent` mounts components using theme variables.
   - `playwright-ui-tester` runs browser tests.
   - `comment-sicko` and `unslop` clean diffs before commit.
