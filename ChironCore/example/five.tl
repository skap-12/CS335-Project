:size = 100
:turn = 90

if :size > 50 [
    repeat 4 [
        forward :size
        right :turn
    ]
]

penup
forward 200
pendown

:trisize = 120
:triturn = 120

repeat 3 [
    forward :trisize
    left :triturn
]