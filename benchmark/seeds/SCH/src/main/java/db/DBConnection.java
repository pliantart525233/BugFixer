/*
 * To change this license header, choose License Headers in Project Properties.
 * To change this template file, choose Tools | Templates
 * and open the template in the editor.
 */

package db;


import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;

/**
 *
 * @author acv
 */
public class DBConnection {
    private static Connection connection;
    private static final String user = "java";
    private static final String password = "java";
    //updated database url
    private static final String database = "jdbc:derby:memory:bugfixer;create=true";

    public static Connection getConnection()
    {
        if (connection == null)
        {
            try
            {
                connection = DriverManager.getConnection(database, user, password);
            } catch (SQLException e)
            {
                e.printStackTrace();
                System.out.println("Could not open database.");
                throw new IllegalStateException(e);

            }
        }
        return connection;
    }

    
}
