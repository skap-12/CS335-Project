#include <stdio.h>
int main() {
    int x = 3;
    int y = 4;
    
    x = x + 2;
    
    if (x >= 5) {
        x = 4;
    }
    
    y = x;
    int z = y + 3;
    int w = x + y;
    
    return 0;
}
