package demo;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
class ShippingTest {
    @Test void belowThreshold() { assertEquals(5, Shipping.fee(49)); }
    @Test void atThreshold() { assertEquals(0, Shipping.fee(50)); }
    @Test void aboveThreshold() { assertEquals(0, Shipping.fee(51)); }
    @Test void negativeSubtotal() { assertThrows(IllegalArgumentException.class, () -> Shipping.fee(-1)); }
}
