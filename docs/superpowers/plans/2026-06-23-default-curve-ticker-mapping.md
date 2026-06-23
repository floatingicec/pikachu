# Default Curve Ticker Mapping Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Correct the Asian swap rate tickers in universes, strategy definitions, and data extraction pipelines to match Bloomberg's default yield curves (e.g. CCSWNI for China, SDSOA for Singapore, HDSW for HK), and rename historical database price entries to preserve history.

**Architecture:** Create a discovery/sync script `scripts/sync_swap_tickers.py` that queries Bloomberg curve constituents using BQL/pdblp to extract canonical tickers for 2Y, 5Y, and 10Y tenors, falling back to a pre-defined verified mapping if Bloomberg is offline. The script will automatically update local configurations and database tables.

**Tech Stack:** Python, pandas, sqlalchemy, pdblp/blpapi, MariaDB.

---

## File Structure & Responsibilities
- Create `scripts/sync_swap_tickers.py`: The utility to discover, map, and write the updated tickers to config files and the database.
- Modify `json/universes.json`: Replaces the legacy guessed swap tickers with the resolved tickers.
- Modify `src/strategies/signal_base.py`: Updates the strategy code mapping of rate names to actual Bloomberg tickers.
- Modify `scripts/extract_swap_rates.py`: Updates the `curve_mappings` to use the correct curve constituent prefixes.

---

### Task 1: Create the Discovery and Sync Script

**Files:**
- Create: `scripts/sync_swap_tickers.py`
- Test: `tests/test_sync_swap_tickers.py`

- [ ] **Step 1: Write the failing test for the sync script mapping resolution**
  We will write a test checking that `resolve_tickers` returns the correct canonical tickers under a mocked Bloomberg session.

  Create `tests/test_sync_swap_tickers.py` containing:
  ```python
  import pytest
  from unittest.mock import MagicMock
  import pandas as pd
  import sys
  from pathlib import Path

  PROJECT_ROOT = Path(__file__).resolve().parent.parent
  sys.path.append(str(PROJECT_ROOT))

  from scripts.sync_swap_tickers import resolve_tickers, FALLBACK_MAPPINGS

  def test_resolve_tickers_offline():
      # When Bloomberg is offline/unreachable, it should return the fallback mapping
      res = resolve_tickers(use_live=False)
      assert res["SGD-OIS"]["2Y"] == "SDSOA2 Curncy"
      assert res["CNY-3m"]["5Y"] == "CCSWNI5 Curncy"
      assert res["HKD-3m"]["10Y"] == "HDSW10 Curncy"

  def test_resolve_tickers_mock_live():
      # Mock the pdblp bulkref connection
      mock_con = MagicMock()
      # Mock YCSW0527 Index constituents
      mock_df = pd.DataFrame({
          "value": ["SDSOA1 Curncy", "SDSOA2 Curncy", "SDSOA5 Curncy", "SDSOA10 Curncy"]
      })
      mock_con.bulkref.return_value = mock_df
      
      res = resolve_tickers(use_live=True, con=mock_con)
      assert res["SGD-OIS"]["2Y"] == "SDSOA2 Curncy"
      assert res["SGD-OIS"]["5Y"] == "SDSOA5 Curncy"
      assert res["SGD-OIS"]["10Y"] == "SDSOA10 Curncy"
  ```

- [ ] **Step 2: Run the test to verify it fails**
  Run: `pytest tests/test_sync_swap_tickers.py -v`
  Expected: FAIL with ModuleNotFoundError (since `scripts/sync_swap_tickers` is not created yet).

- [ ] **Step 3: Implement `scripts/sync_swap_tickers.py`**
  Create `scripts/sync_swap_tickers.py` with the following content:
  ```python
  import os
  import sys
  import json
  import re
  from pathlib import Path
  import pandas as pd
  from sqlalchemy import create_engine, text

  PROJECT_ROOT = Path(__file__).resolve().parent.parent
  sys.path.append(str(PROJECT_ROOT))

  from src.core.cfg_base import sql_string

  CURVES_TO_SYNC = {
      "JPY-OIS": "YCSW0195 Index",
      "CNY-3m": "YCSW0181 Index",
      "KRW-3m": "YCSW0057 Index",
      "SGD-OIS": "YCSW0527 Index",
      "HKD-3m": "YCSW0010 Index",
      "THB-OIS-Onsh": "YCSW0146 Index"
  }

  FALLBACK_MAPPINGS = {
      "JPY-OIS": {"2Y": "JYSOA2 Curncy", "5Y": "JYSOA5 Curncy", "10Y": "JYSOA10 Curncy"},
      "CNY-3m": {"2Y": "CCSWNI2 Curncy", "5Y": "CCSWNI5 Curncy", "10Y": "CCSWNI10 Curncy"},
      "KRW-3m": {"2Y": "KWSW2 Curncy", "5Y": "KWSW5 Curncy", "10Y": "KWSW10 Curncy"},
      "SGD-OIS": {"2Y": "SDSOA2 Curncy", "5Y": "SDSOA5 Curncy", "10Y": "SDSOA10 Curncy"},
      "HKD-3m": {"2Y": "HDSW2 Curncy", "5Y": "HDSW5 Curncy", "10Y": "HDSW10 Curncy"},
      "THB-OIS-Onsh": {"2Y": "THBOS2 Curncy", "5Y": "THBOS5 Curncy", "10Y": "THBOS10 Curncy"}
  }

  OLD_MAPPINGS = {
      "JPY-OIS": {"2Y": "JYYS2 Curncy", "5Y": "JYYS5 Curncy", "10Y": "JYYS10 Curncy"},
      "CNY-3m": {"2Y": "CCNYS2 Curncy", "5Y": "CCNYS5 Curncy", "10Y": "CCNYS10 Curncy"},
      "KRW-3m": {"2Y": "KWSYS2 Curncy", "5Y": "KWSYS5 Curncy", "10Y": "KWSYS10 Curncy"},
      "SGD-OIS": {"2Y": "SDYS2 Curncy", "5Y": "SDYS5 Curncy", "10Y": "SDYS10 Curncy"},
      "HKD-3m": {"2Y": "HDYS2 Curncy", "5Y": "HDYS5 Curncy", "10Y": "HDYS10 Curncy"},
      "THB-OIS-Onsh": {"2Y": "THBYS2 Curncy", "5Y": "THBYS5 Curncy", "10Y": "THBYS10 Curncy"}
  }

  def resolve_tickers(use_live=False, con=None):
      if not use_live:
          return FALLBACK_MAPPINGS
      
      resolved = {}
      for curve_key, bbg_curve in CURVES_TO_SYNC.items():
          try:
              df = con.bulkref(bbg_curve, "CURVE_INSTRUMENT_TICKERS")
              if df is None or df.empty or "value" not in df.columns:
                  resolved[curve_key] = FALLBACK_MAPPINGS[curve_key]
                  continue
              
              tickers = df["value"].tolist()
              curve_res = {}
              for tenor in ["2Y", "5Y", "10Y"]:
                  num_val = tenor[:-1]
                  pattern = rf"([A-Z]+){num_val}\s+Curncy"
                  match_ticker = None
                  for t in tickers:
                      if re.match(pattern, t, re.IGNORECASE):
                          match_ticker = t
                          break
                  if match_ticker:
                      curve_res[tenor] = match_ticker
                  else:
                      curve_res[tenor] = FALLBACK_MAPPINGS[curve_key][tenor]
              resolved[curve_key] = curve_res
          except Exception:
              resolved[curve_key] = FALLBACK_MAPPINGS[curve_key]
      return resolved
  ```

- [ ] **Step 4: Run the test to verify it passes**
  Run: `pytest tests/test_sync_swap_tickers.py -v`
  Expected: PASS

- [ ] **Step 5: Commit**
  Run: `git add tests/test_sync_swap_tickers.py scripts/sync_swap_tickers.py`
  Run: `git commit -m "feat: implement resolve_tickers in sync_swap_tickers"`

---

### Task 2: Implement File Rewrite Logic in Sync Script

**Files:**
- Modify: `scripts/sync_swap_tickers.py`
- Test: `tests/test_sync_swap_tickers.py`

- [ ] **Step 1: Add a test case for updating configurations**
  Add to `tests/test_sync_swap_tickers.py`:
  ```python
  def test_update_config_files(tmp_path):
      from scripts.sync_swap_tickers import update_config_files
      # Mock universes.json
      univ_file = tmp_path / "universes.json"
      univ_content = {
          "Asia 2 year rates": ["CCNYS2 Curncy", "SDYS2 Curncy"],
          "Asia 5 year rates": ["CCNYS5 Curncy", "SDYS5 Curncy"]
      }
      univ_file.write_text(json.dumps(univ_content, indent=2))
      
      # Mock signal_base.py
      sb_file = tmp_path / "signal_base.py"
      sb_content = '    "Asia 2 year rates": [\n        "CCNYS2", "SDYS2"\n    ],\n    "CCNYS2": "CCNYS2 Curncy",\n    "SDYS2": "SDYS2 Curncy",'
      sb_file.write_text(sb_content)

      # Mock extract_swap_rates.py
      ex_file = tmp_path / "extract_swap_rates.py"
      ex_content = '    curve_mappings = {\n        "CNY-3m": "CCNYS",\n        "SGD-OIS": "SDYS"\n    }'
      ex_file.write_text(ex_content)
      
      mappings = {
          "CNY-3m": {"2Y": "CCSWNI2 Curncy", "5Y": "CCSWNI5 Curncy"},
          "SGD-OIS": {"2Y": "SDSOA2 Curncy", "5Y": "SDSOA5 Curncy"}
      }
      
      update_config_files(mappings, universes_path=univ_file, signal_base_path=sb_file, extract_path=ex_file)
      
      # Assert universes.json updated
      updated_univ = json.loads(univ_file.read_text())
      assert "CCSWNI2 Curncy" in updated_univ["Asia 2 year rates"]
      assert "SDSOA2 Curncy" in updated_univ["Asia 2 year rates"]
      assert "CCNYS2 Curncy" not in updated_univ["Asia 2 year rates"]
      
      # Assert signal_base.py updated
      updated_sb = sb_file.read_text()
      assert '"CCSWNI2"' in updated_sb
      assert '"SDSOA2"' in updated_sb
      assert '"CCNYS2"' not in updated_sb

      # Assert extract_swap_rates.py updated
      updated_ex = ex_file.read_text()
      assert '"CNY-3m": "CCSWNI"' in updated_ex
      assert '"SGD-OIS": "SDSOA"' in updated_ex
  ```

- [ ] **Step 2: Run the test to verify it fails**
  Run: `pytest tests/test_sync_swap_tickers.py -k test_update_config_files -v`
  Expected: FAIL (ImportError or AttributeNameError for `update_config_files`).

- [ ] **Step 3: Implement config rewrite logic**
  Add the following implementation to `scripts/sync_swap_tickers.py`:
  ```python
  def update_config_files(mappings, universes_path=None, signal_base_path=None, extract_path=None):
      if universes_path is None:
          universes_path = Path(PROJECT_ROOT) / "json" / "universes.json"
      if signal_base_path is None:
          signal_base_path = Path(PROJECT_ROOT) / "src" / "strategies" / "signal_base.py"
      if extract_path is None:
          extract_path = Path(PROJECT_ROOT) / "scripts" / "extract_swap_rates.py"

      # 1. Update universes.json
      if universes_path.exists():
          with open(universes_path, "r") as f:
              univ = json.load(f)
          
          for group_name in ["Asia 2 year rates", "Asia 5 year rates", "Asia 10 year rates", "Asia 5yr asset swaps"]:
              if group_name in univ:
                  new_list = []
                  for item in univ[group_name]:
                      replaced = False
                      for curve_key, tenor_map in mappings.items():
                          for tenor, canonical_ticker in tenor_map.items():
                              old_ticker = OLD_MAPPINGS[curve_key][tenor]
                              if item.strip().upper() == old_ticker.upper():
                                  new_list.append(canonical_ticker)
                                  replaced = True
                                  break
                          if replaced:
                              break
                      if not replaced:
                          new_list.append(item)
                  univ[group_name] = new_list
          
          with open(universes_path, "w") as f:
              json.dump(univ, f, indent=2)

      # 2. Update signal_base.py
      if signal_base_path.exists():
          sb_content = signal_base_path.read_text()
          for curve_key, tenor_map in mappings.items():
              for tenor, canonical_ticker in tenor_map.items():
                  old_ticker = OLD_MAPPINGS[curve_key][tenor]
                  old_short = old_ticker.split()[0]
                  new_short = canonical_ticker.split()[0]
                  # Replace long and short tickers
                  sb_content = sb_content.replace(f'"{old_short}"', f'"{new_short}"')
                  sb_content = sb_content.replace(f'"{old_ticker}"', f'"{canonical_ticker}"')
          signal_base_path.write_text(sb_content)

      # 3. Update extract_swap_rates.py
      if extract_path.exists():
          ex_content = extract_path.read_text()
          for curve_key, tenor_map in mappings.items():
              # Extract prefix by removing trailing numbers from 2Y/5Y/10Y tickers
              rep_2y = tenor_map["2Y"].split()[0]
              new_prefix = re.sub(r"\d+$", "", rep_2y)
              old_prefix = OLD_MAPPINGS[curve_key]["2Y"].split()[0]
              old_prefix = re.sub(r"\d+$", "", old_prefix)
              ex_content = ex_content.replace(f'"{curve_key}": "{old_prefix}"', f'"{curve_key}": "{new_prefix}"')
          extract_path.write_text(ex_content)
  ```

- [ ] **Step 4: Run the test to verify it passes**
  Run: `pytest tests/test_sync_swap_tickers.py -k test_update_config_files -v`
  Expected: PASS

- [ ] **Step 5: Commit**
  Run: `git add scripts/sync_swap_tickers.py tests/test_sync_swap_tickers.py`
  Run: `git commit -m "feat: implement update_config_files rewrite logic"`

---

### Task 3: Implement Database Table Rename Operations in Sync Script

**Files:**
- Modify: `scripts/sync_swap_tickers.py`
- Test: `tests/test_sync_swap_tickers.py`

- [ ] **Step 1: Add a test case for database renaming operations**
  Add to `tests/test_sync_swap_tickers.py`:
  ```python
  def test_update_database_tables():
      from scripts.sync_swap_tickers import update_database_tables
      mock_engine = MagicMock()
      mock_conn = MagicMock()
      mock_engine.begin.return_value.__enter__.return_value = mock_conn
      
      mappings = {
          "CNY-3m": {"2Y": "CCSWNI2 Curncy", "5Y": "CCSWNI5 Curncy"},
          "SGD-OIS": {"2Y": "SDSOA2 Curncy", "5Y": "SDSOA5 Curncy"}
      }
      
      update_database_tables(mappings, mock_engine)
      
      # Check that update queries were executed
      assert mock_conn.execute.call_count >= 4
  ```

- [ ] **Step 2: Run the test to verify it fails**
  Run: `pytest tests/test_sync_swap_tickers.py -k test_update_database_tables -v`
  Expected: FAIL (ImportError or AttributeNameError for `update_database_tables`).

- [ ] **Step 3: Implement database rename logic**
  Add the following implementation to `scripts/sync_swap_tickers.py`:
  ```python
  def update_database_tables(mappings, engine):
      with engine.begin() as conn:
          for curve_key, tenor_map in mappings.items():
              for tenor, canonical_ticker in tenor_map.items():
                  old_ticker = OLD_MAPPINGS[curve_key][tenor]
                  
                  # 1. Update daily_prices table: rename symbol to preserve historical prices
                  # We use IGNORE or insert-on-duplicate handling to avoid any constraint issues
                  print(f"Renaming historical database entries in daily_prices: {old_ticker} -> {canonical_ticker}")
                  conn.execute(text(
                      "UPDATE IGNORE daily_prices SET symbol = :new_ticker WHERE symbol = :old_ticker"
                  ), {"new_ticker": canonical_ticker, "old_ticker": old_ticker})
                  
                  # 2. Update universe_tickers table: link new tickers to universes
                  print(f"Updating universe_tickers mapping: {old_ticker} -> {canonical_ticker}")
                  conn.execute(text(
                      "UPDATE IGNORE universe_tickers SET symbol = :new_ticker WHERE symbol = :old_ticker"
                  ), {"new_ticker": canonical_ticker, "old_ticker": old_ticker})
  ```

- [ ] **Step 4: Run the test to verify it passes**
  Run: `pytest tests/test_sync_swap_tickers.py -k test_update_database_tables -v`
  Expected: PASS

- [ ] **Step 5: Commit**
  Run: `git add scripts/sync_swap_tickers.py tests/test_sync_swap_tickers.py`
  Run: `git commit -m "feat: implement update_database_tables database rename logic"`

---

### Task 4: Complete the Sync Execution Entrypoint and Integrate Database Seeding

**Files:**
- Modify: `scripts/sync_swap_tickers.py`

- [ ] **Step 1: Implement the `main` entrypoint**
  Add the `main` block to `scripts/sync_swap_tickers.py` that ties everything together, checks Bloomberg connectivity to decide between live or offline resolution, runs updates, and runs `seed_new_universes.py` to ensure local database mappings match:
  ```python
  def main():
      import argparse
      parser = argparse.ArgumentParser()
      parser.add_argument("--force-live", action="store_true", help="Force querying Bloomberg API")
      args = parser.parse_args()
      
      engine = create_engine(f"{sql_string}pikachu_v2")
      
      use_live = False
      con = None
      if args.force_live:
          try:
              import src.core.api_bloomberg as bw
              con = bw.get_connection()
              use_live = True
              print("Successfully connected to Bloomberg API for live curve constituents query.")
          except Exception as e:
              print(f"Failed to connect to Bloomberg API: {e}. Falling back to pre-defined mapping.")
      
      print("Resolving tickers...")
      mappings = resolve_tickers(use_live=use_live, con=con)
      
      print("Updating config and strategy files...")
      update_config_files(mappings)
      
      print("Updating database tables...")
      update_database_tables(mappings, engine)
      
      print("Re-seeding universes table...")
      try:
          import subprocess
          subprocess.run(
              [sys.executable, str(Path(PROJECT_ROOT) / "scripts" / "seed_new_universes.py")],
              check=True
          )
          print("Universe table successfully re-seeded.")
      except Exception as e:
          print(f"Error seeding new universes: {e}")
          
      print("Sync complete.")

  if __name__ == "__main__":
      main()
  ```

- [ ] **Step 2: Verify all tests in `tests/test_sync_swap_tickers.py` pass**
  Run: `pytest tests/test_sync_swap_tickers.py -v`
  Expected: All tests pass.

- [ ] **Step 3: Commit**
  Run: `git add scripts/sync_swap_tickers.py`
  Run: `git commit -m "feat: add main entrypoint to sync_swap_tickers"`

---

### Task 5: Execute the Sync Script & Verify Configs & Database

**Files:**
- Run: `scripts/sync_swap_tickers.py`
- Modify: `daily_prices`, `universe_tickers` in MariaDB
- Run: `scripts/extract_swap_rates.py`

- [ ] **Step 1: Execute `sync_swap_tickers.py` in offline mode**
  Execute the sync script to apply the pre-defined, researched benchmark mapping immediately to the workspace files and local database.
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe scripts/sync_swap_tickers.py`
  Expected: Logs config file updates, database table renames, and a successful universe table re-seed.

- [ ] **Step 2: Verify `json/universes.json` is updated**
  Read: `json/universes.json`
  Expected: Legacy guessed tickers like `CCNYS2 Curncy`, `SDYS2 Curncy`, `HDYS2 Curncy` are replaced with `CCSWNI2 Curncy`, `SDSOA2 Curncy`, `HDSW2 Curncy`.

- [ ] **Step 3: Run the modified `scripts/extract_swap_rates.py` to ingest historical curve data under correct keys**
  Run: `C:\Users\carso\anaconda3\envs\antig\python.exe scripts/extract_swap_rates.py`
  Expected: Extraction works cleanly, and populates `daily_prices` with data mapped to correct benchmark tickers (e.g. `CCSWNI2 Curncy`).

- [ ] **Step 4: Verify MariaDB price entry updates**
  Run DB query: `SELECT symbol, COUNT(*) FROM daily_prices WHERE symbol IN ('CCSWNI2 Curncy', 'SDSOA2 Curncy', 'HDSW2 Curncy') GROUP BY symbol`
  Expected: Non-zero count showing history has been renamed/loaded successfully.

- [ ] **Step 5: Run tests on `signal_base.py`**
  Run: `pytest tests/` (or general test suite)
  Expected: System is fully integrated and regression-free.

- [ ] **Step 6: Commit all modified files**
  Run: `git status`
  Verify that only configuration files, strategy base files, and extract scripts are updated.
  Run: `git add json/universes.json src/strategies/signal_base.py scripts/extract_swap_rates.py`
  Run: `git commit -m "chore: align rates configurations and database entries with correct Bloomberg benchmarks"`
