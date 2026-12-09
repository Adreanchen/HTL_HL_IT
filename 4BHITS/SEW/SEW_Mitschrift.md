# SEW 2026/27

## RESTful Webservice

Webservices bieten die Möglichkeit Dienste, die ein Server zu Verfügung stell anzusprechen. RESTful Webservices folgen den REST Grundprinzipien. 

Zu diesen zählen: Einfeutige Identifikation von Resourcen:

z.B.: https://shop.thlhl.at/products/67

Verwendung von http - Standardmethoden:

z.B.: GET, POST, PUT, PATCH, DELETE

Analogie objektorientierte Methodevs. RESTful Webservices

​	getUsers()	GET	https://shop.htlhl.at/users

​	updateUser(int id, User user)	PATCH	https://shop.thlhl.at/users/{id}

​	addUser(User user)	POST	https://shop.thlhl.at/users

​	deleteUser(ist id)	DELETE	https://shop.thlhl.at/users/{id}

Statuslose KOmmunikation:

Bei RESTful Webservices gibt es keinen Sitzungsstatus der serverseitig gespeichert wird. Stattdessen muss der Kommunikatiosnzustand im Client gespeichert werden.

​	Vorteile: Neustart des Servers, Skaliebarkeit

<img src="pics/https.png">

## HTTP Client in Java

Java besitzt seit der Version 11 ein modernes HTTP Client API. Dieses ersetzt die Klasse HttpURIConnection, die früher in Java für die HTTP-Kommunikation zuständig war. 

Das API befindet sich im Package `java.net.http` und besteht aus folgenden Klassen bzw. Interfaces:

### Http Request:

Mit dieser Klasse ist es möglich, vollständige HTTP-Methodenaufrufe (GET, POST, ...) - inkl. URL und Daten zu erstellen. Dabei nutzt die Klasse das Builder-Pattern (=Entwurfsmuster).

### Http Client:

Alle mit HttpRequest ertellten Anfragen werden mittels HttpClient gesendet. Wobei diese sowohl synchron als auch asynchron abgesetzt werden können. Synchron bedeutet, das der Aufruf auf das Ergebnis wartet (blockierend). Asynchron bedeutet, das nicht auf das Ergebnis gewartet wird, sondern die nächstfolgende Codezeile sofort ausgeführt wird (nicht blockierend). 

### Http Response:

Diese Klasse repräsentiert die Antwort des Servers. Sie bietet viele hilfreiche Methoden, die richtigsten aber sind:

- `statusCode()` : Liefert den StatusCoder der Antwort
- `body()` : Liefert die Datender Anfrage

Weitere Infos, siehe https://www.baeldung.com/java-9-http-client sowie die Java API-Doc https://docs.oracle.com/en/java/javase/11/. 

## Spring Einführung 

Spring ist eine Backend Technologie mit einem breiten Anwendungsfeld und wird heufig für die Entwicklung von Webanwendungen verwendet, da es im Vergleich zur ursprünglich vorgesehenen JavaEE (Enterprise Edition) wesentlich komfortabler ist. 

Zu den wichtigsten Komponenten des Spring Ökosystems zählen: 

- **Spring Core:** Kernsystem (v.a. Dependency Injection) 
- **Spring MVC:** Model-View-Controller (aufbereitete Daten-GUI-Webservice)
- **Spring Persistence:** Datenbankzugriff 

Aufgrund der komplexen Konfiguration entwickelte sich Spring Boot das auf sinnvolle Defaulteinstellungen setzt. (Convention over Configuration) 

## Dependency Injection (Pattern) 

Dependency = Abhängigkeit 

Was ist eine Abhängigkeit? 

Klasse A hat eine Abhängigkeit zu Klasse B, wenn sie in irgendeiner Form mit dieser interagiert. 

![pics/dependency.png](pics/dependency.png)

z.B.: Klasse A instanziert Klasse B selbst: 

``````java
public class A { 
	private B bDependency; 
	public A() { 
		bDependency = new B(); 
	} 
} 
``````

Oder man injiziert eine Instanz der Klasse B in A (Dependency Injection) 

``````java
publci class A { 
	private B b; 
	public A (B bDependency){ 
		this.b = bDependency; 
	} 
} 
``````

 **Es gibt drei Arten der Injektion:** 

- mittels Konstruktor (siehe Bsp oben) 
- mittels Setter 
- mittels Eigenschaft (z.B. mit Annotierung (Bsp: '@Autowired' in Spring) 

**Vorteile von Dependency Injection:** 

- Trennung von Zuständigkeiten 
- Ein loses gekoppeltes System 
- Sehr hilfreich beim Testen (Test-Mockups werden injiziert) 

### Unveränderliche Objekte / Immutable Objects

Der innere Zustand eines unveränderlichen Objekts bleibt immer konstant, nachdem es erzeugt wurde. Damit ist sichergestellt, dass sich unveränderliche Objekte über die gesamte Lebenszeit gleich verhalten.   

#### Wie kann Unveränderlichkeit erreicht werden?   

- Keine „setter“-Methoden in der API der Klasse zur Verfügung stellen
- Alle Eigenschaften `final` und `private` setzen
- Aberben verbieten (Keine Subklassen) – die Klasse als `final` deklarieren (`public final class User`)

Im JDK sind Beispiele für unveränderliche Klassen: `String`, Wrapper-Klassen wie `Integer` und `Long`, `Locale`, …

#### Vorteile

- Einfach zu verwenden und zu testen
- Automatisch threadsicher und keine Synchronisationsprobleme: Da der innere Zustand nicht verändert werden kann, sehen alle Threads immer das Gleiche.
- Default-`clone()`-Methode funktioniert, keine eigene Implementierung notwendig

Speziell in Multithread-Umgebungen bieten unveränderliche Objekte den entscheidenden Vorteil der Thread-Sicherheit. Webservices beispielsweise sollten immer threadsicher realisiert sein, da viele Clients gleichzeitig darauf zugreifen können.

## Builder (Pattern) 

https://howtodoinjava.com/design-patterns/creational/builder-pattern-in-java

Das **Builder-Entwurfsmuster** ist eine Möglichkeit Objekte zu erstellen. Es hilft bei der Erstellung von unveränderlicher Objekte, die eine große Anzahl an Eigenschaften aufweisen. Wenn man von einem `User`-Objekt ausgeht, das 5 `"final"`-Eigenschaften besitzt (`firstName`, `lastName`, `age`, `phone`, `address`), wovon nur `firstName` und `lastName` verpflichtend sind, führt das zu einer hohen Anzahl von Konstruktoren (*telescoping constructor problem*)

Das **Builder (Pattern)** bietet eine elegante Lösung, bei der die unveränderlichkeit der Objekte erhalten bleibt.

```java
public static void main (String[] args) { 
    User user1 = new User.UserBuilder("Bart", "Simpson") 
        .age(13) 
        .phone("1234567") 
        .address("Springfield?") 
        .build(); 

    System.out.println(user1); 


    User user2 = new User.UserBuilder("James", "Bond") 
        .age(52) 
        .phone("007") 
        // no address 
        .build(); 

    System.out.println(user2); 


    User user3 = new User.UserBuilder("Super", "Man") 
        // no age 
        // no phone 
        // no address 
        .build(); 

    System.out.println(user3); 
} 
```

> Die konkrete Implementierung des `UserBuilder` findet sich im Projekt `BuilderPattern`.

## Singleton (Pattern) 

Das Entwurfsmuster **"Sinleton"** stellt sicher, dass von einer Klasse genau ein Objekt existiert.

**Implementierung:**

```java
public class MySingleton { 
    private static MySingleton instance; 
    private MySingleton() {} 
    public static synchronized MySingleton getInstance() { 
        if (instance == null) { 
            instance = new MySingleton(); 
        } 
        return instance; 
    } 

    // other methods... 
    public int getValue(){ 
        return 1; 
    } 
} 
```

Das Schlüsselwort `"synchronized"` stellt sicher, dass der Singleton nur 1x initialisiert wird (Thread sicher).

Zugriff aus anderer Klasse: `MySingleton.getInstance().getValue()`

**Alternative Implementierung mittels enum:**

```java
public enum MySingleton{ 
    INSTANCE; 
    public MySingleton getInstance(){ 
        return INSTANCE; 
    } 
    // Other Methods ...
} 
```

**Anwendungsbeispiel:**

z.B. Zugriff auf eine zentrale Logging-Funktionalität in eine Datei

> **Vorsicht:** Eine Singleton Implementierung sollte sehr sparsam eingesetzt werden, da die Gefahr besteht, quasi ein Äquivalent zu globalen Variablen zu schaffen. Die Testbarkeit wird darüber hinaus sehr erschwert.

## 0 Auth

Oauth (Open Authorization) ist eine standardisierte, sichere API-Autorisierung für Desktop-, Web-, und Mobile-Anwendungen. Aktuell ist Version 2.0 z.B.: Einem Client wird der Zugriff auf den Resource Server (Rest-API) durch einen Authorization Server gewährt, ohne geheime Details seiner Zugangsdaten dem Resource-Server preiszugeben.

<img src="pics/0AUTH.png">

## Datenstrukturen

Datenstrukturen werden benötigt, um Daten zu speichern, zu organisieren und zu verwalten. Sie ermöglichen die effiziente Verarbeitung von Daten und sind grundlegend für die effektive Implementierung von Algorithmen (sortieren, suchen, …).   

Die wichtigsten Vertreter sind:

### List (z. B. `ArrayList`, `LinkedList`, …)

- Doppelte Objekte erlaubt
- Reihenfolge bleibt erhalten
- Komfortable Alternative zu Arrays

```java
List<String> stringList = new ArrayList<>();
stringList.add("Tim");
```

### Set (z. B. `HashSet`, `TreeSet`, …)

- Menge an Objekten, in der jedes Element nur einmal vorkommt

```java
Set<String> nameSet = new HashSet<>();
nameSet.add("Tim");
```

### Map (z. B. `HashMap`)

- Helfen bei der Speicherung von Schlüssel-Wert-Paaren

```java
Map<String, String> capitalCities = new HashMap<String, String>();
capitalCities.put("England", "London");
```

**Quelle**

- Realisierung von FIFO (First-In – First-Out) und LIFO (Last-In – First-Out) Speichern.

## Datenstrukturen Konzepte

| **Konzept**           | **Interface** |            |         |         |
| --------------------- | ------------- | ---------- | ------- | ------- |
|                       | List          | Queue      | Set     | Map     |
| **Arrays**            | ArrayList     |            |         |         |
| **verkettete Listen** | LinkedList    | LinkedList |         |         |
| **Bäume**             |               |            | TreeSet | TreeMap |
| **Hashtabellen**      |               |            |         | HashMap |

> Eine verkettete List ist eine dynamische Datenstruktur, in der Datenelemente geordnet gespeichert sind.

<img src="./pics/verketteteListe.png" style="zoom:150%;">













