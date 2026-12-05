/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */

package Entries;

import java.sql.Timestamp;

/**
 *
 * @author jvavi
 */
public class ScheduleEntry {
    
    //variables needed
    private String semester;
    private String code;
    private String studentID;
    private String status;
    private Timestamp timestamp;
    
    //constructor
    public ScheduleEntry(String semester, String code, String studentID, String status, Timestamp timestamp) {
        this.semester = semester;
        this.code = code;
        this.studentID = studentID;
        this.status = status;
        this.timestamp = timestamp;
    }
    
    //get methods
    public String getSemester() {
        return semester;
    }

    public String getCode() {
        return code;
    }

    public String getStudentID() {
        return studentID;
    }
    
    public String getStatus() {
        return status;
    }
    
    public Timestamp getTimestamp() {
        return timestamp;
    }
    
    @Override
    public String toString() {
        return semester + " " + code + " " + studentID + " " + status + " " + timestamp;
    }
    
}
