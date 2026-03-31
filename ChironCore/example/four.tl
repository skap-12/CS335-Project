:seed = 25
:unrelated = 90

:a = :seed * 2
forward :a

left :unrelated
forward 100

:b = :seed + 10
right :unrelated
backward :b