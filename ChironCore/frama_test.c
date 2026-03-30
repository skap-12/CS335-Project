/*@ requires x < 10000;
  @ ensures \result == x + 1;
  @*/
int add_one(int x) {
    return x + 1;
}
