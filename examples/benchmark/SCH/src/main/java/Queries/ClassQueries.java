/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */
package Queries;

import Entries.ClassEntry;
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
public class ClassQueries {
    
    //variables needed
    private static Connection connection;
    private static ArrayList<String> faculty = new ArrayList<String>();
    private static PreparedStatement addClass;
    private static PreparedStatement getAllCourseCodes;
    private static PreparedStatement getClassSeats;
    private static PreparedStatement getClassList;
    private static PreparedStatement dropClass;
    private static ResultSet resultSet;
    
    public static void addClass(ClassEntry classEntry)
    {
        //connects to db
        connection = DBConnection.getConnection();
        try
        {
            //sql command + preparedStatement
            addClass = connection.prepareStatement("insert into class (semester, courseCode, seats) values (?, ?, ?)");
            //gets values from db
            addClass.setString(1, classEntry.getSemester());
            addClass.setString(2, classEntry.getCourseCodes());
            addClass.setInt(3, classEntry.getSeats());
            //executes de sql statement
            addClass.executeUpdate();
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        
    }
    
    public static ArrayList<String> getAllCourseCodes(String semester) {
        
        //connects to db
        connection = DBConnection.getConnection();
        ArrayList<String> courseCodes = new ArrayList<>();

        try {
            //prepared statement + sql command
            getAllCourseCodes = connection.prepareStatement("select courseCode from class where semester = ? order by courseCode");
            getAllCourseCodes.setString(1, semester);
            //executes sql command and gets desired value from db
            ResultSet resultSet = getAllCourseCodes.executeQuery();

            while (resultSet.next()) {
                courseCodes.add(resultSet.getString(1));
            }
        } catch (SQLException sqlException) {
            sqlException.printStackTrace();
        }

        return courseCodes;
    }
    
    public static int getClassSeats(String semester, String courseCode)
    {
        //connect to db
        connection = DBConnection.getConnection();
        int seats = 0;
        
        try
        {
            //prepared statement + sql command
            getClassSeats = connection.prepareStatement("select seats from class where semester <= ? and courseCode = ?");
            getClassSeats.setString(1, semester);
            getClassSeats.setString(2, courseCode);
            //executes sql command and gets desired value from db
            resultSet = getClassSeats.executeQuery();
            
            //Gets value of seats if it exists
            if(resultSet.next())
            {
                seats = resultSet.getInt(1);
            }
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        //return value of seats found
        return seats;
        
    }
    
    //method for ComboBoxes
    public static ArrayList<ClassEntry> getClassList()
    {
        //connect to db
        connection = DBConnection.getConnection();
        ArrayList<ClassEntry> classList = new ArrayList<>();
        try
        {
            //prepared statement + sql command
            getClassList = connection.prepareStatement("select semester, courseCode, seats from class order by semester, courseCode");
            
            //executes sql command and gets desired value from db
            resultSet = getClassList.executeQuery();
            
            //adds each classEntry to the arraylist
            while(resultSet.next())
            {
                ClassEntry classEntry = new ClassEntry(resultSet.getString(1), resultSet.getString(2), resultSet.getInt(3));
                classList.add(classEntry);
            }
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        //returns arraylist
        return classList;
        
    }
    
    public static void dropClass(String semester, String courseCode)
    {
        //connect to db
        connection = DBConnection.getConnection();
        
        try
        {
            
            //sql command + preparedStatement
            dropClass = connection.prepareStatement("delete from class where semester >= ? and courseCode = ?");

            //gets values from db
            dropClass.setString(1, semester);
            dropClass.setString(2, courseCode);
            
            //executes the sql statement
            dropClass.executeUpdate();
        }
        
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        
    }
    
}
