package at.htlhl.weatherserver.controllers;

import java.util.List;

import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;

import at.htlhl.weatherserver.model.Temperature;
import at.htlhl.weatherserver.repositories.TemperatureRepository;

@Controller
public class TemperatureDirectViewController {
    private final TemperatureRepository temperatureRepository;

    public TemperatureDirectViewController(TemperatureRepository temperatureRepository) {
        this.temperatureRepository = temperatureRepository;
    }

    @GetMapping("/temperatures-direct")
    public String showTemperatures(Model model) {
        // Retrieve all temperatures form database
        List<Temperature> temperatureList = temperatureRepository.allTemps();

        // Give list to Thymeleaf template
        model.addAttribute("temperatures", temperatureList);

        // Return name of the template (temperatures.html)
        return "temperatures"; // No ".html"
    }
}