import Lean

namespace CryptoLib

open Lean

private def requireTheorem (name : Name) : AttrM Unit := do
  match (← getEnv).find? name with
  | some (.thmInfo _) => pure ()
  | _ => throwError "{name} must be a theorem"

initialize assumptionTag : TagAttribute ←
  registerTagAttribute `crypto_assumption
    "A named hypothesis used as an explicit parameter of a cryptographic theorem."

initialize bridgeTag : TagAttribute ←
  registerTagAttribute `crypto_bridge
    "A theorem connecting mathematical premises to a cryptographic property or model."
    requireTheorem

initialize claimTag : TagAttribute ←
  registerTagAttribute `crypto_claim
    "A cryptographic theorem to include in downstream impact reports."
    requireTheorem

def roles (env : Environment) (name : Name) : Array String := Id.run do
  let mut result := #[]
  if assumptionTag.hasTag env name then result := result.push "assumption"
  if bridgeTag.hasTag env name then result := result.push "bridge"
  if claimTag.hasTag env name then result := result.push "claim"
  return result

def bridges (env : Environment) : Array Name := Id.run do
  let localBridges := (bridgeTag.ext.getState env).foldl (fun acc name => acc.push name) #[]
  let mut result := localBridges
  for index in [:env.header.modules.size] do
    result := result ++ bridgeTag.ext.getModuleEntries env index
  return result.qsort Name.quickLt

end CryptoLib
