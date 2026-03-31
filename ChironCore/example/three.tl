:step = 10
:acc = 0

repeat 4 [
    :acc = :acc + :step
    forward 50
    right 90
]

:target = :acc + 5
left 90
forward :target