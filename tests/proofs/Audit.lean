import Lean.Elab.Command
import Expected

open Lean Amoeba

-- Read the candidate's declarations without importing its syntax into the audit.
run_cmd do
  let candidate ← importModules #[{ module := `Retry }] {}
  for name in [`zeroBudget, `countBounds, `refusalR2, `successR3] do
    let .defnInfo target ← getConstInfo (`Expected ++ name)
      | throwError "{name}: missing expected proposition"
    let some (.thmInfo actual) := candidate.find? name
      | throwError "{name}: missing theorem"
    -- Compare before reduction: even an alias for run is a different target.
    unless actual.type == target.value do
      logError m!"{name}: expected {target.value}, got {actual.type}"
    let axioms ← withEnv candidate (collectAxioms name)
    unless axioms.isEmpty do
      logError m!"{name}: unaccepted axioms {axioms}"
