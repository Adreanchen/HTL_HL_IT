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

## Binärer Baum

<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 570" width="100%" style="max-width:1100px;background:#fff" font-family="sans-serif" font-size="15">
  <g fill="none" stroke="#333" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round">
    <!-- start -->
    <rect x="80" y="70" width="90" height="40"/>
    <text x="100" y="96" fill="#222" stroke="none" font-size="18">start</text>
    <!-- Wurzel -->
    <rect x="480" y="60" width="110" height="98"/>
    <line x1="480" y1="110" x2="590" y2="110"/><line x1="480" y1="134" x2="590" y2="134"/>
    <text x="535" y="93" fill="#222" stroke="none" font-size="24" text-anchor="middle">20</text>
    <text x="486" y="127" fill="#222" stroke="none">left</text>
    <text x="486" y="151" fill="#222" stroke="none">right</text>
    <!-- Knoten links -->
    <rect x="260" y="230" width="110" height="98"/>
    <line x1="260" y1="280" x2="370" y2="280"/><line x1="260" y1="304" x2="370" y2="304"/>
    <text x="315" y="263" fill="#222" stroke="none" font-size="24" text-anchor="middle">15</text>
    <text x="266" y="297" fill="#222" stroke="none">left</text>
    <text x="266" y="321" fill="#222" stroke="none">right</text>
    <!-- Knoten rechts -->
    <rect x="700" y="230" width="110" height="98"/>
    <line x1="700" y1="280" x2="810" y2="280"/><line x1="700" y1="304" x2="810" y2="304"/>
    <text x="755" y="263" fill="#222" stroke="none" font-size="24" text-anchor="middle">27</text>
    <text x="706" y="297" fill="#222" stroke="none">left</text>
    <text x="706" y="321" fill="#222" stroke="none">right</text>
    <!-- Blatt links-links -->
    <rect x="120" y="400" width="110" height="98"/>
    <line x1="120" y1="450" x2="230" y2="450"/><line x1="120" y1="474" x2="230" y2="474"/>
    <text x="175" y="433" fill="#222" stroke="none" font-size="24" text-anchor="middle">8</text>
    <text x="126" y="467" fill="#222" stroke="none">left</text>
    <text x="126" y="491" fill="#222" stroke="none">right</text>
    <!-- Blatt rechts-links -->
    <rect x="540" y="400" width="110" height="98"/>
    <line x1="540" y1="450" x2="650" y2="450"/><line x1="540" y1="474" x2="650" y2="474"/>
    <text x="595" y="433" fill="#222" stroke="none" font-size="24" text-anchor="middle">23</text>
    <text x="546" y="467" fill="#222" stroke="none">left</text>
    <text x="546" y="491" fill="#222" stroke="none">right</text>
    <!-- Blatt rechts-rechts -->
    <rect x="860" y="400" width="110" height="98"/>
    <line x1="860" y1="450" x2="970" y2="450"/><line x1="860" y1="474" x2="970" y2="474"/>
    <text x="915" y="433" fill="#222" stroke="none" font-size="24" text-anchor="middle">32</text>
    <text x="866" y="467" fill="#222" stroke="none">left</text>
    <text x="866" y="491" fill="#222" stroke="none">right</text>
    <!-- NULL-Boxen -->
    <rect x="410" y="350" width="64" height="30"/>
    <rect x="40"  y="525" width="64" height="30"/>
    <rect x="250" y="525" width="64" height="30"/>
    <rect x="440" y="525" width="64" height="30"/>
    <rect x="670" y="525" width="64" height="30"/>
    <rect x="770" y="525" width="64" height="30"/>
    <rect x="990" y="525" width="64" height="30"/>
    <g fill="#222" stroke="none" font-size="16">
      <text x="418" y="371">NULL</text>
      <text x="48"  y="546">NULL</text>
      <text x="258" y="546">NULL</text>
      <text x="448" y="546">NULL</text>
      <text x="678" y="546">NULL</text>
      <text x="778" y="546">NULL</text>
      <text x="998" y="546">NULL</text>
    </g>
    <!-- Pfeillinien -->
    <path d="M170,90 C270,85 420,65 480,60"/>
    <path d="M480,122 C430,125 385,175 370,230"/>
    <path d="M590,146 C640,150 690,180 700,230"/>
    <path d="M260,292 C235,300 235,350 230,400"/>
    <path d="M370,316 C390,318 408,332 410,350"/>
    <path d="M700,292 C675,300 655,350 650,400"/>
    <path d="M810,316 C840,320 855,360 860,400"/>
    <path d="M120,462 C108,470 106,500 104,525"/>
    <path d="M230,486 C245,490 250,505 250,525"/>
    <path d="M540,462 C520,470 506,500 504,525"/>
    <path d="M650,486 C665,490 670,505 670,525"/>
    <path d="M860,462 C845,470 836,500 834,525"/>
    <path d="M970,486 C985,490 990,505 990,525"/>
    <!-- Pfeilspitzen -->
    <polyline points="468.4,66 480,60 467.6,56"/>
    <polyline points="368.3,217.1 370,230 378,219.7"/>
    <polyline points="692.7,219.2 700,230 702.5,217.2"/>
    <polyline points="226.2,387.6 230,400 236.2,388.6"/>
    <polyline points="403.7,338.7 410,350 413.7,337.6"/>
    <polyline points="646.2,387.6 650,400 656.2,388.6"/>
    <polyline points="853.5,388.7 860,400 863.5,387.5"/>
    <polyline points="100,512.6 104,525 110,513.4"/>
    <polyline points="245,513 250,525 255,513"/>
    <polyline points="500,512.6 504,525 510,513.4"/>
    <polyline points="665,513 670,525 675,513"/>
    <polyline points="830,512.6 834,525 840,513.4"/>
    <polyline points="985,513 990,525 995,513"/>
  </g>
  <!-- Beschriftungen -->
  <text x="625" y="95" fill="#6a8fd8" font-size="22">Wurzel</text>
  <text x="835" y="275" fill="#6a8fd8" font-size="22">Knoten</text>
  <text x="990" y="440" fill="#6a8fd8" font-size="22">Blatt</text>
</svg>

https://www.cs.usfca.edu/~galles/visualization/AVLtree.html 

https://visualgo.net/en/bst 



