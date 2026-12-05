/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */
package Queries;

import Entries.ClassDescription;
import Entries.StudentEntry;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import db.DBConnection;

/**
 *
 * @author jvavi
 */
public class MultiTableQueries {
    
    //variables needed
    private static Connection connection;
    private static ArrayList<String> faculty = new ArrayList<String>();
    private static PreparedStatement getAllClassDescriptions;
    private static PreparedStatement getScheduledStudentsByClass;
    private static PreparedStatement getWaitlistedStudentsByClass;
    private static ResultSet resultSet;
    
    public static ArrayList<ClassDescription> getAllClassDescriptions(String semester)
    {
        //connect to db
        connection = DBConnection.getConnection();
        ArrayList<ClassDescription> classList = new ArrayList<>();
        try
        {
            //sql command + preparedStatement
            getAllClassDescriptions = connection.prepareStatement
                ("select class.courseCode, course.description, seats from class, course where semester = ? "
                        + "and class.courseCode = course.courseCode order by class.courseCode");
            //gets values from db
            getAllClassDescriptions.setString(1, semester);
            //executes de sql statement
            resultSet = getAllClassDescriptions.executeQuery();
            
            //adds each classEntry to the arraylist
            while(resultSet.next())
            {
                ClassDescription classDescription = new ClassDescription(resultSet.getString(1), resultSet.getString(2), resultSet.getInt(3));
                classList.add(classDescription);
            }
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        //returns the arraylist
        return classList;
        
    }
    
    public static ArrayList<StudentEntry> getScheduledStudentsByClass(String semester, String courseCode)
    {
        //connect to db
        connection = DBConnection.getConnection();
        
        ArrayList<StudentEntry> studentList = new ArrayList<>();
        
        try
        {
            //guess how many times this function generated an error (tip, it was over 5 when only accounting grammar errors (such as writibg lasName instead of lastName))
            //sql command + preparedStatement
            getScheduledStudentsByClass = connection.prepareStatement
                ("select student.studentID, student.firstName, student.lastName from student, schedule where "
                        + "student.studentID = schedule.studentID and schedule.semester = ? and schedule.courseCode = ? "
                        + "and schedule.status = 'Waitlisted' order by student.lastName, student.firstName, student.studentID");
            
            //gets values from db
            getScheduledStudentsByClass.setString(1, semester);
            getScheduledStudentsByClass.setString(2, courseCode);
            
            //executes the sql statement
            resultSet = getScheduledStudentsByClass.executeQuery();

            //adds each studentEntry to the arraylist
            while(resultSet.next())
            {
                StudentEntry student = new StudentEntry(resultSet.getString(1), resultSet.getString(2), resultSet.getString(3));
                studentList.add(student);
            }
        }
        
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        
        //returns the arraylist
        return studentList;

    }
    
    public static ArrayList<StudentEntry> getWaitlistedStudentsByClass(String semester, String courseCode)
    {
        //connect to db
        connection = DBConnection.getConnection();
        
        ArrayList<StudentEntry> studentList = new ArrayList<>();
        
        try
        {
            //sql command + preparedStatement
            getWaitlistedStudentsByClass = connection.prepareStatement
                ("select student.studentID, student.firstName, student.lastName from student, schedule where "
                        + "student.studentID = schedule.studentID and schedule.semester = ? and schedule.courseCode = ? "
                        + "and schedule.status = 'Waitlisted' order by schedule.timestamp desc");
            
            //gets values from db
            getWaitlistedStudentsByClass.setString(1, semester);
            getWaitlistedStudentsByClass.setString(2, courseCode);
            
            //executes the sql statement
            resultSet = getWaitlistedStudentsByClass.executeQuery();

            //adds each studentEntry to the arraylist
            while(resultSet.next())
            {
                StudentEntry student = new StudentEntry(resultSet.getString(1), resultSet.getString(2), resultSet.getString(3));
                studentList.add(student);
            }
            
        }
        
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        
        //returns the arraylist
        return studentList;

    }
    
}
