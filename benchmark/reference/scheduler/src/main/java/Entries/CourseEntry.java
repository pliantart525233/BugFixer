/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */
package Entries;

/**
 *
 * @author jvavi
 */
public class CourseEntry {
    
    //variables needed
    private String code;
    private String description;
    
    //constructor
    public CourseEntry(String code, String description) {
        this.code = code;
        this.description = description;
    }

    //get methods
    public String getCode() {
        return code;
    }

    public String getDescription() {
        return description;
    }
    
    @Override
    public String toString() {
        return code + " " + description;
    }
    
}
