import CryptoLib.Registry

open Lean Meta Elab Tactic

/-- Apply the first registered bridge whose conclusion matches the main goal. -/
elab "crypto_reduce" : tactic => withMainContext do
  let goal ← getMainGoal
  for bridge in CryptoLib.bridges (← getEnv) do
    let state ← saveState
    try
      let rule ← mkConstWithFreshMVarLevels bridge
      replaceMainGoal (← goal.apply rule)
      return
    catch _ =>
      state.restore
  throwError "No imported crypto_bridge theorem applies to the goal"
