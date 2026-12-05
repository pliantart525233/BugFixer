/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */

package Entries;

/**
 *
 * @author jvavi
 */
public class ClassDescription {
    
    //variables needed
    private String code;
    private String description;
    private int seats;
    
    //constructor
    public ClassDescription(String code, String description, int seats) {
        this.code = code;
        this.description = description;
        this.seats = seats;
    }

    //get methods
    public String getCode() {
        return code;
    }

    public String getDescription() {
        return description;
    }
    
    public int getSeats() {
        return seats;
    }
    
    @Override
    public String toString() {
        return code + " " + description + " " + seats;
    }
    
}
