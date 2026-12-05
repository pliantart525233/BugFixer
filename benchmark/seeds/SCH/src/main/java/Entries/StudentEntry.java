/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */
package Entries;

/**
 *
 * @author jvavi
 */
public class StudentEntry {
    
    //variables needed
    private String studentID;
    private String firstName;
    private String lastName;
    
    //constructor
    public StudentEntry(String studentID, String firstName, String lastName) {
        this.studentID = studentID;
        this.firstName = firstName;
        this.lastName = lastName;
    }

    //get methods
    public String getStudentID() {
        return studentID;
    }

    public String getFirstName() {
        return firstName;
    }
    
    public String getLastName() {
        return lastName;
    }
    
    @Override
    public String toString() {
        return lastName + ", " + firstName;
    }
    
}
