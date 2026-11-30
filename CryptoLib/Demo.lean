import CryptoLib.Bridges.BinaryExperiment
import CryptoLib.Tactics.Reduce

namespace CryptoLib.BinaryExperiment

/-- The observation from combining a secret bit with a uniform mask. -/
def mask (secret randomBit : Bool) : Bool := secret != randomBit

@[crypto_claim]
theorem mask_exactSecrecy : ExactSecrecy mask := by
  crypto_reduce
  show SwapCoupling mask
  exact ⟨rfl, rfl⟩

end CryptoLib.BinaryExperiment
