package demo;
public class Shipping {
    public static int fee(int subtotal) {
        if (subtotal < 0) throw new IllegalArgumentException("negative subtotal");
        return subtotal > 50 ? 0 : 5;
    }
}
