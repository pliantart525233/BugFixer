import org.junit.jupiter.api.*;
import static org.junit.jupiter.api.Assertions.*;
import java.sql.*;
import java.util.*;
import Entries.*;
import Queries.*;
import db.DBConnection;

public class IndependentSchedulerTest {
    static Connection c;
    static final String FALL="Fall 2031", SPRING="Spring 2032", CODE="MATH220", OTHER="ECON102";
    static void sql(String q) throws SQLException {try(Statement s=c.createStatement()){s.executeUpdate(q);}}
    @BeforeAll static void init() throws Exception {
        c=DBConnection.getConnection();
        sql("create table student (studentID varchar(20) primary key, firstName varchar(30), lastName varchar(30))");
        sql("create table course (courseCode varchar(20) primary key, description varchar(80))");
        sql("create table class (semester varchar(30), courseCode varchar(20), seats int, primary key(semester,courseCode))");
        sql("create table schedule (semester varchar(30), courseCode varchar(20), studentID varchar(20), status varchar(20), timestamp timestamp, primary key(semester,courseCode,studentID))");
    }
    @BeforeEach void seed() throws Exception {
        sql("delete from schedule"); sql("delete from class"); sql("delete from student"); sql("delete from course");
        for(String id:List.of("A","B","C","D","E")) sql("insert into student values ('"+id+"','Name','"+id+"')");
        sql("insert into course values ('"+CODE+"','Programming'), ('"+OTHER+"','Theory')");
        sql("insert into class values ('"+FALL+"','"+CODE+"',2), ('"+SPRING+"','"+CODE+"',3), ('"+FALL+"','"+OTHER+"',2)");
    }
    void entry(String sem,String code,String id,String status,int order)throws Exception{
        try(PreparedStatement s=c.prepareStatement("insert into schedule values (?,?,?,?,?)")){
            s.setString(1,sem);s.setString(2,code);s.setString(3,id);s.setString(4,status);s.setTimestamp(5,new Timestamp(4000000L+order*1000L));s.executeUpdate();
        }
    }
    String status(String sem,String code,String id)throws Exception{
        try(PreparedStatement s=c.prepareStatement("select status from schedule where semester=? and courseCode=? and studentID=?")){
            s.setString(1,sem);s.setString(2,code);s.setString(3,id);try(ResultSet r=s.executeQuery()){return r.next()?r.getString(1):null;}
        }
    }
    @Test void capacityBoundary()throws Exception{
        entry(FALL,CODE,"A","Scheduled",1);entry(FALL,CODE,"B","Scheduled",2);
        ScheduleQueries.scheduleStudent(FALL,CODE,"D");assertEquals("Waitlisted",status(FALL,CODE,"D"));
    }
    @Test void scheduledCountIgnoresWaitlist()throws Exception{
        entry(FALL,CODE,"A","Scheduled",1);entry(FALL,CODE,"B","Scheduled",2);entry(FALL,CODE,"C","Waitlisted",3);
        assertEquals(2,ScheduleQueries.getScheduledStudentCount(FALL,CODE));
    }
    @Test void semesterCountIsolation()throws Exception{
        entry(FALL,CODE,"A","Scheduled",1);entry(SPRING,CODE,"A","Scheduled",2);entry(SPRING,CODE,"B","Scheduled",3);entry(SPRING,CODE,"C","Waitlisted",4);
        assertEquals(1,ScheduleQueries.getScheduledStudentCount(FALL,CODE));
        assertEquals(2,ScheduleQueries.getScheduledStudentCount(SPRING,CODE));
    }
    @Test void fifoQueue()throws Exception{
        entry(FALL,CODE,"C","Waitlisted",1);entry(FALL,CODE,"B","Waitlisted",2);
        assertEquals(List.of("C","B"),ScheduleQueries.getWaitlistedStudentsByClass(FALL,CODE).stream().map(ScheduleEntry::getStudentID).toList());
        assertEquals(List.of("C","B"),MultiTableQueries.getWaitlistedStudentsByClass(FALL,CODE).stream().map(StudentEntry::getStudentID).toList());
    }
    @Test void rosterStatus()throws Exception{
        entry(FALL,CODE,"A","Scheduled",1);entry(FALL,CODE,"C","Waitlisted",2);
        assertEquals(List.of("A"),MultiTableQueries.getScheduledStudentsByClass(FALL,CODE).stream().map(StudentEntry::getStudentID).toList());
    }
    @Test void duplicateCrossSemester()throws Exception{
        entry(SPRING,CODE,"A","Scheduled",1);assertTrue(ScheduleQueries.scheduleStudent(SPRING,CODE,"A").contains("already"));
        ScheduleQueries.scheduleStudent(FALL,CODE,"A");assertNotNull(status(FALL,CODE,"A"));
    }
    @Test void studentScheduleScope()throws Exception{
        entry(FALL,CODE,"A","Scheduled",1);entry(SPRING,CODE,"A","Scheduled",2);
        assertEquals(1,ScheduleQueries.getScheduleByStudent(FALL,"A").size());
    }
    @Test void updateIsolation()throws Exception{
        entry(FALL,CODE,"A","Waitlisted",1);entry(SPRING,CODE,"A","Waitlisted",2);
        ScheduleQueries.updateScheduleEntry(new ScheduleEntry(SPRING,CODE,"A","Scheduled",new Timestamp(5000)));
        assertEquals("Waitlisted",status(FALL,CODE,"A"));assertEquals("Scheduled",status(SPRING,CODE,"A"));
    }
    @Test void studentDropIsolation()throws Exception{
        entry(FALL,CODE,"A","Scheduled",1);entry(SPRING,CODE,"A","Scheduled",2);
        ScheduleQueries.dropStudentScheduleByCourse(FALL,"A",CODE);assertNull(status(FALL,CODE,"A"));assertEquals("Scheduled",status(SPRING,CODE,"A"));
    }
    @Test void classDeletionIsolation()throws Exception{
        entry(FALL,CODE,"A","Scheduled",1);entry(SPRING,CODE,"A","Scheduled",2);
        ScheduleQueries.dropScheduleByCourse(FALL,CODE);ClassQueries.dropClass(FALL,CODE);
        assertNull(status(FALL,CODE,"A"));assertEquals("Scheduled",status(SPRING,CODE,"A"));assertEquals(3,ClassQueries.getClassSeats(SPRING,CODE));
    }
}
