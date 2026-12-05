/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */
package Queries;

import Entries.CourseEntry;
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
public class CourseQueries {
    
    //variables needed
    private static Connection connection;
    private static ArrayList<String> faculty = new ArrayList<String>();
    private static PreparedStatement addCourse;
    private static PreparedStatement getAllCourseCodes;
    private static PreparedStatement getCourseList;
    private static ResultSet resultSet;
    
    public static void addCourse(CourseEntry course)
    {
        //connect to db
        connection = DBConnection.getConnection();
        try
        {
            //sql command + preparedStatement
            addCourse = connection.prepareStatement("insert into course (courseCode, description) values (?, ?)");
            //gets values from db
            addCourse.setString(1, course.getCode());
            addCourse.setString(2, course.getDescription());
            //executes de sql statement
            addCourse.executeUpdate();
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        
    }
    
    //adds a course
    public static void addCourser(CourseEntry course) {
        addCourse(course);
    }
    
    public static ArrayList<String> getAllCourseCodes()
    {
        //connect to db
        connection = DBConnection.getConnection();
        ArrayList<String> courseCodes = new ArrayList<>();
        try
        {
            //sql command + preparedStatement
            getAllCourseCodes = connection.prepareStatement("select courseCode from course order by courseCode");
            //executes de sql statement
            resultSet = getAllCourseCodes.executeQuery();
            
            //adds each classEntry to the arraylist
            while(resultSet.next())
            {
                //the codes below where tests that didn't work, or I prefered to make in a different way
                //CourseEntry course = new CourseEntry(resultSet.getString(1), resultSet.getString(2));
                //courseCodes.add(resultSet.getString("courseCode"));
                courseCodes.add(resultSet.getString(1));
            }
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        //returns arraylist
        return courseCodes;
        
    }
    
    //method for ComboBoxes
    public static ArrayList<CourseEntry> getCourseList() {
        
        //connect to db
        connection = DBConnection.getConnection();
        ArrayList<CourseEntry> courseCodes = new ArrayList<>();
        
        try
        {
            //sql command + preparedStatement
            getCourseList = connection.prepareStatement("select courseCode, description from course order by courseCode");
            //executes de sql statement
            resultSet = getCourseList.executeQuery();
            
            //adds each CourseEntry to the arraylist
            while(resultSet.next())
            {
                CourseEntry course = new CourseEntry(resultSet.getString(1), resultSet.getString(2));
                courseCodes.add(course);
            }
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        //returns arraylist
        return courseCodes;
        
    }
    
}
