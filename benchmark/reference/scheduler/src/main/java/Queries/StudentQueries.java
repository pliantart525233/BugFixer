/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */
package Queries;

import Entries.StudentEntry;
import db.DBConnection;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;

/**
 *
 * @author jvavi
 */
public class StudentQueries {
    
    //variables needed
    private static Connection connection;
    private static ArrayList<String> faculty = new ArrayList<String>();
    private static PreparedStatement addStudent;
    private static PreparedStatement getAllStudents;
    private static PreparedStatement getStudent;
    private static PreparedStatement dropStudent;
    private static ResultSet resultSet;
    
    public static void addStudent(StudentEntry student)
    {
        //connect to db
        connection = DBConnection.getConnection();
        try
        {
            //sql command + preparedStatement
            addStudent = connection.prepareStatement("insert into student (studentID, firstName, lastName) values (?, ?, ?)");
            //gets values from db
            addStudent.setString(1, student.getStudentID());
            addStudent.setString(2, student.getFirstName());
            addStudent.setString(3, student.getLastName());
            //executes de sql statement
            addStudent.executeUpdate();
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        
    }
    
    public static ArrayList<StudentEntry> getAllStudents()
    {
        //connect to db
        connection = DBConnection.getConnection();
        ArrayList<StudentEntry> studentList = new ArrayList<>();
        try
        {
            //sql command + preparedStatement
            getAllStudents = connection.prepareStatement("select studentID, firstName, lastName from student order by lastName, firstName, studentID");
            //executes de sql statement
            resultSet = getAllStudents.executeQuery();
            
            //adds each StudentEntry to the arraylist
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
        //returns the arraylist with the student entries
        return studentList;
        
    }
    
    //gets all students
    public static ArrayList<StudentEntry> getCourseList()
    {
        return getAllStudents();
    }
    
    public static StudentEntry getStudent(String studentID)
    {
        //connect to db
        connection = DBConnection.getConnection();
        
        StudentEntry student = null;
        
        try
        {
            //sql command + preparedStatement
            getStudent = connection.prepareStatement("select studentID, firstName, lastName from student where studentID = ?");
            
            //gets values from db
            getStudent.setString(1, studentID);
            
            //executes the sql statement
            resultSet = getStudent.executeQuery();

            //gets the student, if the student exists
            if(resultSet.next())
            {
                student = new StudentEntry(resultSet.getString(1), resultSet.getString(2), resultSet.getString(3));
            }
            
        }
        
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        
        //returns student
        return student;

    }

    public static void dropStudent(String studentID)
    {
        //connect to db
        connection = DBConnection.getConnection();
        
        try
        {
            //sql command + preparedStatement
            dropStudent = connection.prepareStatement("delete from student where studentID = ?");
            
            //gets values from db
            dropStudent.setString(1, studentID);
            
            //executes the sql statement
            dropStudent.executeUpdate();
            
        }
        
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }

    }
    
}
