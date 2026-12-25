$1 >= 100 { next }

{
    fee += 8
}

END {
    print fee + 0
}
