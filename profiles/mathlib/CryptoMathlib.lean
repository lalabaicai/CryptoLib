import Mathlib.Data.Fintype.Card
import CryptoLib.Registry

namespace CryptoMathlib

/-- Equality of counts of tapes on which two events hold in a common sample space. -/
def EqualEventCounts {Tape : Type u} (left right : Tape → Prop)
    [Fintype {t // left t}] [Fintype {t // right t}] : Prop :=
  Fintype.card {t // left t} = Fintype.card {t // right t}

@[crypto_bridge]
theorem equalEventCounts_of_equiv {Tape : Type u} (left right : Tape → Prop)
    [Fintype {t // left t}] [Fintype {t // right t}]
    (matchTapes : {t // left t} ≃ {t // right t}) : EqualEventCounts left right :=
  Fintype.card_congr matchTapes

end CryptoMathlib
