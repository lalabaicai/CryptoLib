import CryptoLib.Registry
import Init.Data.List.Perm

namespace CryptoLib.BinaryExperiment

/-- The first argument is the secret bit. The second is a uniform random bit. -/
abbrev Experiment := Bool → Bool → Bool

/-- The two equally weighted observations, listed in order of the random bit. -/
def samples (game : Experiment) (secret : Bool) : List Bool :=
  [game secret false, game secret true]

/-- Permutation of the lists preserves multiplicity at both observable outputs. -/
def ExactSecrecy (game : Experiment) : Prop :=
  (samples game false).Perm (samples game true)

@[crypto_assumption]
def SwapCoupling (game : Experiment) : Prop :=
  game false false = game true true ∧ game false true = game true false

end CryptoLib.BinaryExperiment
