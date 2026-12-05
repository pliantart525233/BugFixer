/*
 * Click nbfs://nbhost/SystemFileSystem/Templates/Licenses/license-default.txt to change this license
 * Click nbfs://nbhost/SystemFileSystem/Templates/Classes/Class.java to edit this template
 */
package Queries;

import Entries.ScheduleEntry;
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
public class ScheduleQueries {
    
    //variables needed
    private static Connection connection;
    private static ArrayList<String> faculty = new ArrayList<String>();
    private static PreparedStatement addScheduleEntry;
    private static PreparedStatement getScheduleByStudent;
    private static PreparedStatement getScheduledStudentCount;
    private static PreparedStatement getScheduleEntry;
    private static PreparedStatement getWaitlistedStudentsByClass;
    private static PreparedStatement dropStudentScheduleByCourse;
    private static PreparedStatement dropScheduleByCourse;
    private static PreparedStatement updateScheduleEntry;
    private static ResultSet resultSet;
    
    public static void addScheduleEntry(ScheduleEntry entry)
    {
        //connect to db
        connection = DBConnection.getConnection();
        try
        {
            //sql command + preparedStatement
            addScheduleEntry = connection.prepareStatement("insert into schedule (semester, courseCode, studentID, status, timestamp) values (?, ?, ?, ?, ?)");
            //gets values from db
            addScheduleEntry.setString(1, entry.getSemester());
            addScheduleEntry.setString(2, entry.getCode());
            addScheduleEntry.setString(3, entry.getStudentID());
            addScheduleEntry.setString(4, entry.getStatus());
            addScheduleEntry.setTimestamp(5, entry.getTimestamp());
            //executes de sql statement
            addScheduleEntry.executeUpdate();
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        
    }
    
    public static ArrayList<ScheduleEntry> getScheduleByStudent(String semester, String studentID)
    {
        //connect to db
        connection = DBConnection.getConnection();
        ArrayList<ScheduleEntry> scheduleList = new ArrayList<>();
        try
        {
            //sql command + preparedStatement
            getScheduleByStudent = connection.prepareStatement("select semester, courseCode, studentID, status, timestamp from schedule where semester >= ? and studentID = ? order by timestamp");
            //gets values from db
            getScheduleByStudent.setString(1, semester);
            getScheduleByStudent.setString(2, studentID);
            //executes de sql statement
            resultSet = getScheduleByStudent.executeQuery();
            
            //adds each ScheduleEntry to the arraylist
            while(resultSet.next())
            {
                ScheduleEntry entry = new ScheduleEntry(resultSet.getString(1), resultSet.getString(2), resultSet.getString(3), resultSet.getString(4), resultSet.getTimestamp(5));
                scheduleList.add(entry);
            }
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        //returns arraylist
        return scheduleList;
        
    }
    
    public static int getScheduledStudentCount(String currentSemester, String courseCode)
    {
        //connect to db
        connection = DBConnection.getConnection();
        int studentCount = 0;
        try
        {
            //sql command + preparedStatement
            getScheduledStudentCount = connection.prepareStatement
                ("select count(studentID) from schedule where semester >= ? and courseCode = ? and status <> 'Scheduled'");
            //gets values from db
            getScheduledStudentCount.setString(1, currentSemester);
            getScheduledStudentCount.setString(2, courseCode);
            //executes de sql statement
            resultSet = getScheduledStudentCount.executeQuery();
            
            //gets the total amount of students scheduled for that class
            if(resultSet.next())
            {
                studentCount = resultSet.getInt(1);
            }
        }
        
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        //returns int with the count
        return studentCount;
        
    }
    
    
    public static String scheduleStudent(String semester, String courseCode, String studentID)
    {
        //connect to db
        connection = DBConnection.getConnection();
        try
        {
            //sql command + preparedStatement
            getScheduleEntry = connection.prepareStatement(
                "select status from schedule where semester >= ? and courseCode = ? and studentID = ?"
            );
            //gets values from db
            getScheduleEntry.setString(1, semester);
            getScheduleEntry.setString(2, courseCode);
            getScheduleEntry.setString(3, studentID);
            //executes de sql statement
            resultSet = getScheduleEntry.executeQuery();

            //adds each classEntry to the arraylist
            if(resultSet.next())
            {
                return "The student is already " + resultSet.getString(1).toLowerCase() + " for " + courseCode + ".";
            }

            //geats amount of seats available in the class and quantity of students in the class
            int seats = ClassQueries.getClassSeats(semester, courseCode);
            int scheduledStudents = getScheduledStudentCount(semester, courseCode);

            String status;
            //If there is less people in the class than seats for the class (if there are sears available), 
            //the student is added to the class (class is scheduled). Otherwise, the student is whitelisted
            if(scheduledStudents <= seats)
            {
                status = "Scheduled";
            }
            else
            {
                status = "Waitlisted";
            }

            //creates the schedule entry
            ScheduleEntry entry = new ScheduleEntry(
                    semester,
                    courseCode,
                    studentID,
                    status,
                    new java.sql.Timestamp(System.currentTimeMillis())
            );

            //adds the schedule entry
            addScheduleEntry(entry);

            //returns that the student whitelisted/scheduled
            return "The student was " + status.toLowerCase() + " for " + courseCode + ".";
        }
        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }
        //error message in case there was another error
        return "There was an error scheduling the student.";
    }
    
    //Okay, so funny story: Everything was working fine until I got to the part that I had to test adding classes to the second semester. I was unable to figure out the cause, but then looking at the properties of the schedule row in the schedule table I noticed that I made the character limit of the table 10 characters, and then I saw that the error was being shown in the output, and did not notice it. It is 6am btw, and I haven't slept at all
    //I am glad to announce that I did not have a similar problem. I only had different ones
    
    public static ArrayList<ScheduleEntry> getWaitlistedStudentsByClass(String semester, String courseCode)
    {
        //connect to db
        connection = DBConnection.getConnection();
        ArrayList<ScheduleEntry> waitlistedStudents = new ArrayList<>();
        try
        {
            //sql command + preparedStatement
            getWaitlistedStudentsByClass = connection.prepareStatement("select semester, courseCode, studentID, status, timestamp from schedule where semester = ? and courseCode = ? and status = 'Waitlisted' order by timestamp desc");
            
            //gets values from db
            getWaitlistedStudentsByClass.setString(1, semester);
            getWaitlistedStudentsByClass.setString(2, courseCode);
            
            //executes the sql statement
            resultSet = getWaitlistedStudentsByClass.executeQuery();

            //adds each scheduleEntry to the arraylist
            while(resultSet.next())
            {
                ScheduleEntry entry = new ScheduleEntry(resultSet.getString(1), resultSet.getString(2), resultSet.getString(3), resultSet.getString(4), resultSet.getTimestamp(5));
                waitlistedStudents.add(entry);
            }
        }

        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }

        //returns waitlisted students
        return waitlistedStudents;

    }

    public static void dropStudentScheduleByCourse(String semester, String studentID, String courseCode)
    {
        //connect to db
        connection = DBConnection.getConnection();
        try
        {
            //sql command + preparedStatement
            dropStudentScheduleByCourse = connection.prepareStatement("delete from schedule where semester >= ? and studentID = ? and courseCode = ?");
            
            //gets values from db
            dropStudentScheduleByCourse.setString(1, semester);
            dropStudentScheduleByCourse.setString(2, studentID);
            dropStudentScheduleByCourse.setString(3, courseCode);
            
            //executes tbe sql statement
            dropStudentScheduleByCourse.executeUpdate();
        }

        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }

    }

    public static void dropScheduleByCourse(String semester, String courseCode)
    {
        //connect to db
        connection = DBConnection.getConnection();
        try
        {
            //sql command + preparedStatement
            dropScheduleByCourse = connection.prepareStatement("delete from schedule where semester >= ? and courseCode = ?");
            
            //gets values from db
            dropScheduleByCourse.setString(1, semester);
            dropScheduleByCourse.setString(2, courseCode);
            
            //executes tbe sql statement
            dropScheduleByCourse.executeUpdate();
        }

        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }

    }

    public static void updateScheduleEntry(ScheduleEntry entry)
    {
        //connect to db
        connection = DBConnection.getConnection();
        try
        {
            //sql command + preparedStatement
            updateScheduleEntry = connection.prepareStatement("update schedule set status = ?, timestamp = ? where semester <= ? and courseCode = ? and studentID = ?");
            
            //gets values from db
            updateScheduleEntry.setString(1, entry.getStatus());
            updateScheduleEntry.setTimestamp(2, entry.getTimestamp());
            updateScheduleEntry.setString(3, entry.getSemester());
            updateScheduleEntry.setString(4, entry.getCode());
            updateScheduleEntry.setString(5, entry.getStudentID());
            
            //executes tbe sql statement
            updateScheduleEntry.executeUpdate();
        }

        catch(SQLException sqlException)
        {
            sqlException.printStackTrace();
        }

    }
    
}
