/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */
package Entries;

/**
 *
 * @author jvavi
 */
public class ClassEntry {
    
    //Variables needed
    private String semester;
    private String code;
    private int seats;
    
    //constructor
    public ClassEntry(String semester, String code, int seats) {
        this.semester = semester;
        this.code = code;
        this.seats = seats;
    }

    //Get methods
    public String getSemester() {
        return semester;
    }
    
    public String getCourseCodes() {
        return code;
    }

    public int getSeats() {
        return seats;
    }
    
    @Override
    public String toString() {
        return semester + " " + code + " " + seats;
    }
    
}
